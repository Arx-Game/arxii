"""Fuzz: the frame a look is cut to, and the address it is served from (#4151).

From the docstrings of ``world.roster.services.gallery``:

    "Every crop is LOOK_WIDTH:LOOK_HEIGHT", four wide and five high.
    "Shrink and move a 4:5 frame until it lies inside the image, when its size is known."
    "Below this a face is a smudge": a frame under 60 pixels wide is refused.
    "An NSFW picture can't be a look."
    "The crop is a Cloudinary transformation inserted after ``/upload/``. A URL that is not a
    Cloudinary delivery URL is returned as it is."
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
import pytest

from evennia_extensions.models import Media
from world.roster.factories import TenureMediaFactory
from world.roster.models import TenureMedia
from world.roster.services.gallery import LookNotAllowedError, look_url, set_look

sizes = st.none() | st.tuples(st.integers(1, 3000), st.integers(1, 3000))
corners = st.integers(0, 4000)
widths = st.integers(1, 4000)


class TheFrame(HypothesisTestCase):
    @settings(max_examples=30)
    @given(size=sizes, x=corners, y=corners, width=widths, nsfw=st.booleans())
    @example(size=(1000, 1000), x=100, y=50, width=400, nsfw=False)
    @example(size=(600, 1000), x=500, y=900, width=400, nsfw=False)
    @example(size=(400, 400), x=0, y=0, width=900, nsfw=False)
    @example(size=(1000, 1000), x=0, y=0, width=10, nsfw=False)
    @example(size=(1000, 1000), x=0, y=0, width=59, nsfw=False)
    @example(size=(1000, 1000), x=0, y=0, width=60, nsfw=False)
    @example(size=None, x=5, y=6, width=300, nsfw=False)
    @example(size=(1000, 1000), x=0, y=0, width=200, nsfw=True)
    def test_it_is_the_frame_asked_for_moved_and_shrunk_only_as_far_as_it_must(
        self, size: tuple[int, int] | None, x: int, y: int, width: int, nsfw: bool
    ) -> None:
        flush_cache()  # an earlier example's rows were rolled back; forget them
        wide, high = size or (None, None)
        link = TenureMediaFactory(media__width=wide, media__height=high, media__is_nsfw=nsfw)
        # The widest 4:5 frame an image holds is its width, or four fifths of its height.
        fits = width if size is None else min(width, wide, high * 4 // 5)

        if nsfw or fits < 60:
            with pytest.raises(LookNotAllowedError) as caught:
                set_look(link, x=x, y=y, width=width, mood=None)
            assert caught.value.user_message == (
                "An NSFW picture can't be a look."
                if nsfw
                else "That frame is too small to show a face."
            )
            link.refresh_from_db()
            assert not link.is_look
            return
        set_look(link, x=x, y=y, width=width, mood=None)
        link.refresh_from_db()

        assert link.is_look
        assert link.crop_width == fits
        # Five high for every four wide, to the nearest pixel.
        assert abs(link.crop_height * 4 - fits * 5) <= 2
        if size is None:
            assert (link.crop_x, link.crop_y) == (x, y)
            return
        assert link.crop_x + link.crop_width <= wide
        assert link.crop_y + link.crop_height <= high
        # It moved only if it had to: it sits where it was put, or against the far edge.
        assert link.crop_x == x or link.crop_x == wide - link.crop_width < x
        assert link.crop_y == y or link.crop_y == high - link.crop_height < y


class TheAddress(HypothesisTestCase):
    @given(
        x=corners,
        y=corners,
        quarter=st.integers(15, 1000),
        tail=st.from_regex(r"[\w/]+", fullmatch=True),
    )
    @example(x=10, y=20, quarter=50, tail="v17/char_1/abc.jpg")
    def test_a_looks_crop_goes_after_upload_and_nothing_else_changes(
        self, x: int, y: int, quarter: int, tail: str
    ) -> None:
        delivery = "https://res.cloudinary.com/arx/image/upload/"
        crop = {"crop_x": x, "crop_y": y, "crop_width": quarter * 4}
        stored = Media(cloudinary_url=delivery + tail)
        pasted = Media(cloudinary_url="https://example.com/a.png")

        cut = f"c_crop,x_{x},y_{y},w_{quarter * 4},h_{quarter * 5}"
        assert look_url(TenureMedia(media=stored, **crop)) == f"{delivery}{cut}/{tail}"
        assert look_url(TenureMedia(media=stored)) == delivery + tail
        assert look_url(TenureMedia(media=pasted, **crop)) == "https://example.com/a.png"
        assert look_url(None) is None
