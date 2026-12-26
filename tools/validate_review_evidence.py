"""Checks that a pull request names its issue and shows a picture of a screen change.

CI (``.github/workflows/spec-evidence.yml``) imports these. ``closing_issue_number``,
``linked_issue_number``, ``no_issue_reason`` and ``is_dependabot_login`` decide whether a PR
says which issue it closes. ``frontend_screenshot_errors`` decides whether a PR that
changes screen code shows a picture of it (#5310, #5745). The per-commit review report this
module once validated was removed in #5484: the evidence challenge now judges proof.
"""

from __future__ import annotations

from http import HTTPStatus
import re
import urllib.error
import urllib.request

_PLACEHOLDER = re.compile(r"(?:TBD|TODO|FILL[- ]?ME|<[^>]+>)", re.IGNORECASE)
_LISTED_SCREENS = 5
# A body that links more images than this is refused rather than fetched one by one on
# the runner (#5310).
_MAX_CHECKED_URLS = 20
_ISSUE_LINK = re.compile(r"^(Refs|Closes)\s+#([0-9]+)\.?\s*$", re.MULTILINE)
# `^` (not `\A`) so the line can appear anywhere in the body, not only as the
# very first character: the requirement is that the PR names its closing
# issue, not that it leads with it (#3938).
_CLOSING_ISSUE_LINK = re.compile(r"^Closes\s+#([0-9]+)\.?\s*$", re.MULTILINE)
_DEPENDABOT_LOGINS = frozenset({"dependabot[bot]", "dependabot-preview[bot]"})
# A chore or dependency PR that closes no issue says why on a line of its own (#5310).
_NO_ISSUE_LINE = re.compile(r"^No issue:\s*(.+)$", re.MULTILINE)
# A frontend PR that changes no screen says so instead of attaching a picture (#5310).
_NO_VISUAL_CHANGE_LINE = re.compile(r"^No visual change:\s*(.+)$", re.MULTILINE)
_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\((https://[^)\s]+)\)")
_HTML_IMAGE = re.compile(r"<img\b[^>]*\bsrc=\"(https://[^\"]+)\"", re.IGNORECASE)
# Hosts where GitHub stores images dragged into a comment or PR body.
_GITHUB_ATTACHMENT_HOSTS = (
    "https://github.com/user-attachments/",
    "https://user-images.githubusercontent.com/",
    "https://private-user-images.githubusercontent.com/",
)


def linked_issue_number(body: str) -> str | None:
    """Return the first workflow issue reference in a PR body, if present.

    A PR that names no issue at all, such as a dependency update, may say why
    with a ``No issue:`` line instead.
    """
    match = _ISSUE_LINK.search(body)
    return match.group(2) if match else None


def closing_issue_number(body: str) -> str | None:
    """Return the first issue that the PR body explicitly closes."""
    match = _CLOSING_ISSUE_LINK.search(body)
    return match.group(1) if match else None


def is_dependabot_login(login: str | None) -> bool:
    """Return whether a pull-request author is a Dependabot account."""
    return login in _DEPENDABOT_LOGINS


def _stated_reason(body: str, pattern: re.Pattern[str]) -> str | None:
    match = pattern.search(body)
    if not match:
        return None
    reason = match.group(1).strip()
    return reason if _usable(reason) else None


def no_issue_reason(body: str) -> str | None:
    """Return the reason a chore or dependency PR closes no issue, if it states one (#5310)."""
    return _stated_reason(body, _NO_ISSUE_LINE)


def no_visual_change_reason(body: str) -> str | None:
    """Return the reason a frontend PR carries no screenshot, if it states one (#5310)."""
    return _stated_reason(body, _NO_VISUAL_CHANGE_LINE)


def hosted_image_urls(body: str, repository: str) -> list[str]:
    """Return the images in a PR body that GitHub hosts for this repository.

    A person drops an image into the body, or an older PR links one it pushed to the
    repository before CI took the pictures (#5745).

    Only these count as evidence of what a screen looks like: a badge from a bot
    or an outside host is an image too, and the SonarCloud comment carries one.
    """
    urls = _MARKDOWN_IMAGE.findall(body) + _HTML_IMAGE.findall(body)
    return [url for url in urls if is_hosted_image_url(url, repository)]


def is_hosted_image_url(url: str, repository: str) -> bool:
    """Return whether GitHub hosts this image for this repository.

    CI fetches only these: a PR body is text anyone with edit access can write, so an
    unfiltered fetch would let an author point the runner anywhere.
    """
    own_raw = f"https://raw.githubusercontent.com/{repository}/"
    return url.startswith((own_raw, *_GITHUB_ATTACHMENT_HOSTS))


def unreachable_images(urls: list[str], timeout: float = 15.0) -> list[str]:
    """Return each URL that does not answer with an image.

    It asks for the first byte with GET rather than HEAD: a signed attachment URL is
    signed for one method and can refuse a HEAD.
    """
    if len(urls) > _MAX_CHECKED_URLS:
        return [f"{len(urls)} images; at most {_MAX_CHECKED_URLS} are checked"]
    failures: list[str] = []
    for url in urls:
        request = urllib.request.Request(url, headers={"Range": "bytes=0-0"})  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                kind = response.headers.get("Content-Type", "")
                ok = response.status in {HTTPStatus.OK, HTTPStatus.PARTIAL_CONTENT}
                if not ok or not kind.startswith("image/"):
                    failures.append(f"{url} ({response.status}, {kind or 'no type'})")
        except (urllib.error.URLError, TimeoutError) as error:
            failures.append(f"{url} ({error})")
    return failures


def frontend_screenshot_errors(
    body: str, changed: list[str], repository: str, evidence_specs: list[str]
) -> list[str]:
    """Return errors when a PR changes a screen and shows no picture of it (#5310).

    A change to non-test ``frontend/src/**/*.tsx`` needs one of three things: a spec in
    ``frontend/e2e/evidence/`` that the PR adds or changes, whose pictures CI takes
    (#5745; ``evidence_specs`` comes from ``tools/evidence_specs.py``); an image hosted on
    GitHub in the PR body; or a ``No visual change: <reason>`` line.
    """
    screens = [path for path in changed if is_screen_file(path)]
    if not screens:
        return []
    if evidence_specs or no_visual_change_reason(body) is not None:
        return []
    images = hosted_image_urls(body, repository)
    if not images:
        listed = ", ".join(screens[:_LISTED_SCREENS])
        if len(screens) > _LISTED_SCREENS:
            listed += " ..."
        return [
            f"this PR changes screen code ({listed}) and shows no picture of it. Add or "
            "change a spec in `frontend/e2e/evidence/`, and CI takes its pictures; or drop "
            "an image into the PR body; or add a line `No visual change: <reason>`."
        ]
    return [f"screenshot does not load: {failure}" for failure in unreachable_images(images)]


def is_screen_file(path: str) -> bool:
    """Return whether a changed path is frontend screen code rather than a test."""
    if not path.startswith("frontend/src/") or not path.endswith(".tsx"):
        return False
    if path.startswith("frontend/src/test/") or "/__tests__/" in path:
        return False
    return not path.endswith((".test.tsx", ".spec.tsx", ".stories.tsx"))


def _usable(value: str) -> bool:
    return bool(value) and not _PLACEHOLDER.search(value)
