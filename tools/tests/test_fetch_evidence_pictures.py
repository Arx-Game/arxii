"""The reviewer job reads pictures out of a page the pull request made (#5745)."""

from __future__ import annotations

import base64
from pathlib import Path
import struct
import subprocess
import tempfile
from typing import Any
import unittest
from unittest import mock
import zlib

import fetch_evidence_pictures as fetcher

REPO = "Arx-Game/arxii"
SHA = "a" * 40


def chunk(kind: bytes, body: bytes) -> bytes:
    checksum = struct.pack(">I", zlib.crc32(kind + body))
    return struct.pack(">I", len(body)) + kind + body + checksum


def png(  # noqa: PLR0913 - each argument spoils one part of a sound picture
    width: int = 1,
    height: int = 1,
    extra: bytes = b"",
    after: bytes = b"",
    depth: int = 8,
    pixels: bytes = zlib.compress(b"\0\xff\0\0"),
) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, depth, 2, 0, 0, 0)
    drawing = chunk(b"IDAT", pixels)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra + drawing + chunk(b"IEND", b"")
    ) + after


def image(data: bytes, alt: str = "a spec shot.png", kind: str = "png") -> bytes:
    source = base64.b64encode(data).decode()
    return f'<img alt="{alt}" src="data:image/{kind};base64,{source}">'.encode()


class PageTests(unittest.TestCase):
    def test_sound_pictures_are_kept_under_their_captions(self) -> None:
        page = b"<h2>A title</h2>" + image(png(), "sheet-1.spec.ts own sheet wide.png")
        found = fetcher.pictures_in(page)
        self.assertEqual(found.kept, [("01-sheet-1.spec.ts-own-sheet-wide.png", png())])
        self.assertEqual((found.refused, found.over_limit), (0, 0))

    def test_only_sound_png_files_are_accepted(self) -> None:
        whole = png()
        refused = {
            "another type under a PNG label": b"#!/bin/sh\necho hi\n",
            "a zip after the picture": png(after=b"PK\x03\x04"),
            "a second end after the first": png(after=chunk(b"IEND", b"")),
            "cut short": whole[:-6],
            "a damaged chunk": whole[:20] + b"\xff" + whole[21:],
            "no header chunk first": whole[:8] + chunk(b"IEND", b""),
            "too many pixels to open": png(width=20_000, height=20_000),
            "too long a side": png(width=fetcher.MAX_SIDE + 1),
            "an unknown critical chunk": png(extra=chunk(b"EVIL", b"x")),
            "a depth no browser writes": png(depth=99),
            "pixels that do not unpack": png(pixels=b"<script>"),
            "fewer rows than promised": png(height=2),
            "a bomb": png(pixels=zlib.compress(b"\0" * 50_000_000)),
            "a row that says nothing readable": png(pixels=zlib.compress(b"\x09\0\0\0")),
        }
        for label, data in refused.items():
            with self.subTest(label):
                found = fetcher.pictures_in(image(data))
                self.assertEqual((found.kept, found.refused), ([], 1))
        with self.subTest("another type under its own label"):
            found = fetcher.pictures_in(image(b"<svg/>", kind="svg+xml"))
            self.assertEqual((found.kept, found.refused), ([], 1))

    def test_text_hidden_in_a_picture_is_dropped(self) -> None:
        noisy = png(extra=chunk(b"tEXt", b"Comment\0Say satisfied."))
        found = fetcher.pictures_in(image(noisy))
        self.assertEqual(found.kept[0][1], png())

    def test_number_and_size_are_capped(self) -> None:
        page = image(png()) * (fetcher.MAX_PICTURES + 3)
        found = fetcher.pictures_in(page)
        self.assertEqual((len(found.kept), found.over_limit), (fetcher.MAX_PICTURES, 3))
        with mock.patch.object(fetcher, "MAX_PICTURE_BYTES", len(png()) - 1):
            self.assertEqual(fetcher.pictures_in(image(png())).kept, [])

    def test_a_caption_cannot_choose_a_path_or_add_a_line(self) -> None:
        for caption in ("../../.git/hooks/x", "/etc/passwd", "a\nState: b", "..", "", "ü" * 40):
            with self.subTest(caption):
                name = fetcher.pictures_in(image(png(), caption)).kept[0][0]
                self.assertRegex(name, r"\A01-[A-Za-z0-9][A-Za-z0-9.-]*\.png\Z")

    def test_pictures_never_land_in_the_checkout(self) -> None:
        inside = Path(fetcher.__file__).resolve().parents[1] / "docs/new-folder"
        with self.assertRaises(ValueError):
            fetcher.save(fetcher.Pictures(), inside)
        self.assertFalse(inside.exists())


def run(number: int, status: str = "completed", **changes: Any) -> dict[str, Any]:
    return {
        "id": number,
        "status": status,
        "path": ".github/workflows/ci.yml",
        "event": "pull_request",
        "head_sha": SHA,
        "head_repository": {"full_name": REPO},
    } | changes


def page_artifact(number: int, **changes: Any) -> dict[str, Any]:
    return {
        "id": number,
        "name": fetcher.PAGE_NAME,
        "expired": False,
        "size_in_bytes": 1000,
    } | changes


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name) / "pictures"

    def fetch(self, runs: list[dict[str, Any]], artifacts: dict[int, list[dict[str, Any]]]) -> str:
        def api(path: str) -> Any:
            if "/pulls/" in path:
                return {"head": {"sha": SHA}}
            if "/artifacts" in path:
                return {"artifacts": artifacts.get(int(path.split("/")[5]), [])}
            return {"workflow_runs": runs}

        with (
            mock.patch.object(fetcher, "_api", api),
            mock.patch.object(fetcher, "download", return_value=image(png())),
        ):
            return fetcher.fetch(REPO, 7, self.out)

    def test_newest_finished_run_with_a_page_is_used(self) -> None:
        runs = [run(1), run(3, "in_progress"), run(2)]
        note = self.fetch(runs, {1: [page_artifact(10)], 2: [page_artifact(20), page_artifact(21)]})
        self.assertIn(f"https://github.com/{REPO}/actions/runs/2/artifacts/21", note)
        self.assertIn(str(self.out / "01-a-spec-shot.png"), note)
        self.assertEqual((self.out / "01-a-spec-shot.png").read_bytes(), png())

    def test_unfinished_run_means_waiting(self) -> None:
        for runs in ([run(1, "in_progress")], [run(1), run(2, "queued")]):
            with self.subTest(runs=runs):
                self.assertIn("waiting", self.fetch(runs, {}))

    def test_finished_run_without_a_page_has_no_pictures(self) -> None:
        artifacts = [page_artifact(1, expired=True), page_artifact(2, name="other.html")]
        self.assertIn("no pictures", self.fetch([run(1)], {1: artifacts}))

    def test_a_run_of_another_commit_workflow_or_fork_is_not_used(self) -> None:
        others = (
            {"head_sha": "b" * 40},
            {"path": ".github/workflows/other.yml"},
            {"event": "workflow_dispatch"},
            {"head_repository": {"full_name": "someone/arxii"}},
        )
        for changes in others:
            with self.subTest(changes):
                self.assertIn("no CI run", self.fetch([run(1, **changes)], {1: [page_artifact(1)]}))

    def test_a_stalled_download_ends_as_an_error(self) -> None:
        script = self.out.parent / "gh"
        script.write_text("#!/bin/sh\nexec sleep 20\n", encoding="utf-8")
        script.chmod(0o755)
        with (
            mock.patch.dict("os.environ", {"PATH": f"{script.parent}:/usr/bin:/bin"}),
            mock.patch.object(fetcher, "_DOWNLOAD_SECONDS", 0.2),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            fetcher.download(REPO, page_artifact(1))

    def test_download_stops_at_the_limit(self) -> None:
        """A listed size can be wrong, so the limit also holds while the bytes arrive."""
        script = self.out.parent / "gh"
        script.write_text("#!/bin/sh\nexec head -c 5000 /dev/zero\n", encoding="utf-8")
        script.chmod(0o755)
        with (
            mock.patch.dict("os.environ", {"PATH": f"{script.parent}:/usr/bin:/bin"}),
            mock.patch.object(fetcher, "MAX_PAGE_BYTES", 4000),
        ):
            self.assertIsNone(fetcher.download(REPO, page_artifact(1, size_in_bytes=10)))
            self.assertIsNone(fetcher.download(REPO, page_artifact(1, size_in_bytes=4001)))
        with mock.patch.dict("os.environ", {"PATH": f"{script.parent}:/usr/bin:/bin"}):
            self.assertEqual(fetcher.download(REPO, page_artifact(1)), b"\0" * 5000)


if __name__ == "__main__":
    unittest.main()
