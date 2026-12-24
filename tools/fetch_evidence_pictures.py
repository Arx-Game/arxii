"""Fetch the pictures CI took of a pull request, for the evidence reviewer (#5745).

``.github/workflows/evidence-challenge.yml`` runs this from the default branch before the
model starts. It finds the newest finished CI run for the pull request's head commit,
downloads the picture page that run uploaded, and writes the pictures in it to ``--out``.
It prints a note for the reviewer's prompt.

The page was made by the pull request's own code, and the reviewer job holds a secret, so
everything in the page is untrusted:

- the download stops at ``MAX_PAGE_BYTES``, and nothing in it is unpacked or run;
- only base64 PNG images are read out of it. Each is checked chunk by chunk, its pixels
  are unpacked and counted, and it is written again with its drawing chunks alone, so no
  text, profile or trailing data comes along;
- at most ``MAX_PICTURES`` are kept, each under ``MAX_PICTURE_BYTES`` and ``MAX_PIXELS``;
- a file name is a number and the ASCII letters, digits, dots and hyphens of its caption;
- ``--out`` must be a new directory outside the checkout;
- the note holds only words from this file, numbers and those file names.
"""

from __future__ import annotations

import argparse
import base64
import binascii
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import struct
import subprocess
import threading
from typing import Any
import zlib

CI_WORKFLOW = ".github/workflows/ci.yml"
# upload-artifact names an unzipped artifact after its file.
PAGE_NAME = "evidence-pictures.html"
MAX_PICTURES = 20
MAX_PICTURE_BYTES = 5 * 1024 * 1024
MAX_PAGE_BYTES = 60 * 1024 * 1024
MAX_SIDE = 20_000
MAX_PIXELS = 40_000_000
_NAME_LENGTH = 60
_DOWNLOAD_SECONDS = 120

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_CHUNK_OVERHEAD = 12
_IHDR_LENGTH = 13
# The browser writes 8-bit pictures. Samples per pixel for each PNG colour type it can use.
_SAMPLES = {0: 1, 2: 3, 4: 2, 6: 4}
_LAST_ROW_FILTER = 4
# The chunks that draw the picture. Text, profiles, metadata and animation are dropped.
_DRAWING_CHUNKS = frozenset(
    {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"sBIT", b"pHYs"}
)
# frontend/e2e/support/evidencePage.ts writes every picture in exactly this form.
_PICTURE = re.compile(
    rb'<img alt="([^"<>]{0,2000})" src="data:image/png;base64,([A-Za-z0-9+/=]+)">'
)


@dataclass
class Pictures:
    """What one page held: the pictures kept, and how many were not."""

    kept: list[tuple[str, bytes]] = field(default_factory=list)
    refused: int = 0
    over_limit: int = 0


def clean_png(data: bytes) -> bytes | None:
    """Return the PNG with only its drawing chunks, or None when it is not a sound PNG."""
    if len(data) > MAX_PICTURE_BYTES or not data.startswith(_PNG_MAGIC):
        return None
    chunks = _chunks(data)
    kinds = [kind for kind, _ in chunks]
    if kinds[:1] != [b"IHDR"] or kinds.count(b"IHDR") != 1 or kinds[-1] != b"IEND":
        return None
    # An upper-case first letter marks a chunk that a decoder may not skip.
    if any(kind[:1].isupper() and kind not in _DRAWING_CHUNKS for kind in kinds):
        return None
    header = chunks[0][1]
    pixels = b"".join(body for kind, body in chunks if kind == b"IDAT")
    if not _sound_header(header) or not _sound_pixels(header, pixels):
        return None
    drawing = [_chunk(kind, body) for kind, body in chunks if kind in _DRAWING_CHUNKS]
    return _PNG_MAGIC + b"".join(drawing)


def _chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """Return each chunk's kind and body, or nothing when the file is not whole.

    Data after the end chunk counts as damage: it is how one file passes for two kinds.
    """
    chunks: list[tuple[bytes, bytes]] = []
    position = len(_PNG_MAGIC)
    while position < len(data):
        end = position + _CHUNK_OVERHEAD + int.from_bytes(data[position : position + 4], "big")
        kind, body = data[position + 4 : position + 8], data[position + 8 : end - 4]
        ended = bool(chunks) and chunks[-1][0] == b"IEND"
        if ended or end > len(data) or data[position:end] != _chunk(kind, body):
            return []
        chunks.append((kind, body))
        position = end
    return chunks


def _chunk(kind: bytes, body: bytes) -> bytes:
    checksum = zlib.crc32(kind + body)
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def _sound_header(body: bytes) -> bool:
    if len(body) != _IHDR_LENGTH:
        return False
    width, height, depth, colour, *methods = struct.unpack(">IIBBBBB", body)
    return (
        0 < width <= MAX_SIDE
        and 0 < height <= MAX_SIDE
        and width * height <= MAX_PIXELS
        and depth == 8  # noqa: PLR2004
        and colour in _SAMPLES
        and not any(methods)
    )


def _sound_pixels(header: bytes, compressed: bytes) -> bool:
    """Return whether the picture data unpacks to exactly the rows the header promises.

    The model's API refuses a picture it cannot read, which would end the review.
    """
    width, height, _, colour = struct.unpack(">IIBB", header[:10])
    row = 1 + width * _SAMPLES[colour]
    unpacker = zlib.decompressobj()
    try:
        # Never more than one byte over the promised size, whatever the data expands to.
        rows = unpacker.decompress(compressed, row * height + 1)
    except zlib.error:
        return False
    return (
        len(rows) == row * height
        and unpacker.eof
        and not unpacker.unused_data
        and max(rows[::row]) <= _LAST_ROW_FILTER
    )


def file_name(number: int, caption: bytes) -> str:
    """Return a safe file name that still says which picture this is."""
    text = caption.decode("ascii", "ignore").removesuffix(".png")
    words = re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9.]+", "-", text)).strip("-.")
    # The end of a caption names the picture; its start names the spec.
    return f"{number:02d}-{words[-_NAME_LENGTH:].strip('-.') or 'picture'}.png"


def pictures_in(page: bytes) -> Pictures:
    """Read the PNG pictures out of an untrusted page."""
    found = Pictures()
    for match in _PICTURE.finditer(page):
        if len(found.kept) == MAX_PICTURES:
            found.over_limit += 1
            continue
        try:
            png = clean_png(base64.b64decode(match.group(2), validate=True))
        except binascii.Error:
            png = None
        if png is None:
            found.refused += 1
        else:
            found.kept.append((file_name(len(found.kept) + 1, match.group(1)), png))
    # An image in any other form: another type, or a page this script cannot read.
    found.refused += page.count(b"<img") - len(_PICTURE.findall(page))
    return found


def ci_runs(runs: list[dict[str, Any]], repository: str, head_sha: str) -> list[dict[str, Any]]:
    """Return this repository's own CI runs for the head commit, newest first."""
    own = [
        run
        for run in runs
        if run["path"].partition("@")[0] == CI_WORKFLOW
        and run["event"] == "pull_request"
        and run["head_sha"] == head_sha
        and (run.get("head_repository") or {}).get("full_name") == repository
    ]
    return sorted(own, key=lambda run: run["id"], reverse=True)


def newest_page(artifacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the newest picture page among a run's artifacts (a re-run adds another)."""
    pages = [a for a in artifacts if a["name"] == PAGE_NAME and not a["expired"]]
    return max(pages, key=lambda artifact: artifact["id"], default=None)


def _api(path: str) -> Any:
    done = subprocess.run(  # noqa: S603
        ["gh", "api", path],  # noqa: S607
        check=True,
        capture_output=True,
        timeout=_DOWNLOAD_SECONDS,
    )
    return json.loads(done.stdout)


def download(repository: str, artifact: dict[str, Any]) -> bytes | None:
    """Return the page's bytes, or None when it is larger than the limit."""
    if artifact["size_in_bytes"] > MAX_PAGE_BYTES:
        return None
    command = ["gh", "api", f"repos/{repository}/actions/artifacts/{int(artifact['id'])}/zip"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:  # noqa: S603
        if process.stdout is None:
            raise RuntimeError
        # A stalled download ends here, as an error, and not at the job's limit.
        stop = threading.Timer(_DOWNLOAD_SECONDS, process.kill)
        stop.start()
        try:
            page = process.stdout.read(MAX_PAGE_BYTES + 1)
            if len(page) > MAX_PAGE_BYTES:
                process.kill()
                return None
            process.wait()
        finally:
            stop.cancel()
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command)
    return page


def save(pictures: Pictures, out: Path) -> None:
    """Write the pictures to a new directory outside the checkout."""
    checkout = Path(__file__).resolve().parents[1]
    if out.resolve().is_relative_to(checkout):
        message = "the pictures must stay outside the checkout"
        raise ValueError(message)
    out.mkdir(parents=True)
    for name, png in pictures.kept:
        (out / name).write_bytes(png)


def pictures_note(pictures: Pictures, out: Path, url: str) -> str:
    """Tell the reviewer where the pictures are and which ones are missing."""
    lines = [f"State: the pictures are here. Picture page to link: {url}"]
    if pictures.kept:
        lines.append(f"Open each of these {len(pictures.kept)} files with the Read tool:")
        lines += [f"- {out / name}" for name, _ in pictures.kept]
    else:
        lines.append("The page holds no picture that this job accepts.")
    if pictures.over_limit:
        lines.append(f"{pictures.over_limit} more are only on the page (limit {MAX_PICTURES}).")
    if pictures.refused:
        lines.append(f"{pictures.refused} images were refused: not a sound PNG, or too large.")
    return "\n".join(lines)


def fetch(repository: str, number: int, out: Path) -> str:
    """Fetch the pictures and return the note for the reviewer."""
    head_sha = _api(f"repos/{repository}/pulls/{number}")["head"]["sha"]
    listing = _api(f"repos/{repository}/actions/runs?head_sha={head_sha}&per_page=100")
    runs = ci_runs(listing["workflow_runs"], repository, head_sha)
    for run in runs:
        if run["status"] != "completed":
            continue
        run_url = f"repos/{repository}/actions/runs/{int(run['id'])}/artifacts"
        page = newest_page(_api(f"{run_url}?name={PAGE_NAME}&per_page=100")["artifacts"])
        if page is None:
            continue
        url = (
            f"https://github.com/{repository}/actions/runs/{int(run['id'])}"
            f"/artifacts/{int(page['id'])}"
        )
        content = download(repository, page)
        if content is None:
            return f"State: too large. This job cannot open the picture page. Page to link: {url}"
        pictures = pictures_in(content)
        save(pictures, out)
        return pictures_note(pictures, out, url)
    if not runs:
        return "State: no CI run. GitHub starts none for a head commit that conflicts with main."
    if any(run["status"] != "completed" for run in runs):
        return "State: waiting. The CI run for the head commit has not finished."
    return "State: no pictures. The finished CI run for the head commit uploaded no picture page."


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(fetch(args.repo, args.pr, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
