"""Fuzz: a listener's way of following speech only ever takes words away (#5350, Task 40).

Statement (owner ruling 2026-12-15): deafness has degrees. Partial hearing garbles speech and
no hearing gives ``"..."``; the band a listener reads at is the lowest of the speaker's, her
language band and her own way of following speech.
"""

from __future__ import annotations

from hypothesis import given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.species.language_constants import Fluency
from world.species.language_services import highest_band, lowest_band, render_speech

ORDER = list(Fluency)
words = st.lists(st.text(alphabet="abcdefgh", min_size=1, max_size=6), min_size=1, max_size=12)
bands = st.sampled_from(ORDER)


def kept(rendered: str) -> int:
    """How many words survive in ``rendered``."""
    return len([word for word in rendered.split() if word != "..."])


def read(text: str, speaker: Fluency, speech_band: Fluency | None) -> str:
    return render_speech(
        text, language=None, speaker_band=speaker, listener_value=0, speech_band=speech_band
    )


class SpeechBandProperties(HypothesisTestCase):
    @given(words=words, speaker=bands)
    def test_no_way_of_following_speech_reads_as_an_ellipsis(self, words, speaker):
        self.assertEqual(read(" ".join(words), speaker, None), "...")

    @given(words=words)
    def test_following_in_full_changes_nothing_a_fluent_speaker_said(self, words):
        text = " ".join(words)
        self.assertEqual(read(text, Fluency.FLUENT, Fluency.FLUENT), text)

    @given(words=words, speaker=bands, first=bands, second=bands)
    def test_a_better_way_of_following_never_keeps_fewer_words(self, words, speaker, first, second):
        text = " ".join(words)
        low, high = sorted((first, second), key=ORDER.index)
        self.assertLessEqual(kept(read(text, speaker, low)), kept(read(text, speaker, high)))

    @given(first=st.one_of(st.none(), bands), second=st.one_of(st.none(), bands))
    def test_none_is_below_every_band_and_best_is_never_below_worst(self, first, second):
        worst = lowest_band(first, second)
        best = highest_band([first, second])
        if first is None or second is None:
            self.assertIsNone(worst)
        else:
            self.assertLessEqual(ORDER.index(worst), ORDER.index(best))
            self.assertIn(worst, (first, second))
            self.assertIn(best, (first, second))
