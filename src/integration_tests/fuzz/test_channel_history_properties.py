"""Fuzz: what a channel keeps, and the name a player speaks under (#5697).

The rules, from the docstrings of ``prune_channel_history`` and ``RosterTenure.speaker_name``
(#3299):

- Each channel keeps its newest messages up to the cap, and a quiet channel loses nothing to
  a busy one. The count of what was removed is handed back.
- The first player of a character speaks under the character's bare name, and every later one
  as "2nd player of Ariel". The account's name never appears.
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.channels.factories import ChannelFactory, ChannelMessageFactory
from world.channels.models import ChannelMessage
from world.channels.services import prune_channel_history
from world.roster.factories import RosterTenureFactory


class ChannelHistoryProperties(HypothesisTestCase):
    @given(
        posts=st.lists(st.integers(0, 2), max_size=12),  # which of three channels, in order
        cap=st.integers(1, 5),
    )
    @example(posts=[0, 0, 1, 0, 0, 1, 0], cap=3)
    @settings(max_examples=30, deadline=None)
    def test_each_channel_keeps_its_newest(self, posts: list[int], cap: int) -> None:
        flush_cache()
        channels = [ChannelFactory() for _ in range(3)]
        written: list[list[int]] = [[], [], []]
        for number in posts:
            written[number].append(ChannelMessageFactory(channel=channels[number]).pk)

        removed = prune_channel_history(cap=cap)

        self.assertEqual(removed, sum(max(0, len(pks) - cap) for pks in written))
        for channel, pks in zip(channels, written, strict=True):
            left = ChannelMessage.objects.filter(channel=channel).values_list("pk", flat=True)
            self.assertEqual(sorted(left), pks[-cap:])


class SpeakerNameProperties(HypothesisTestCase):
    @given(
        spoken=st.sampled_from(
            # English ordinals: 11 to 13 take "th" whatever hundred they are in.
            list(
                {
                    2: "2nd",
                    3: "3rd",
                    4: "4th",
                    10: "10th",
                    11: "11th",
                    12: "12th",
                    13: "13th",
                    20: "20th",
                    21: "21st",
                    22: "22nd",
                    23: "23rd",
                    101: "101st",
                    111: "111th",
                }.items()
            )
        )
    )
    @settings(max_examples=30, deadline=None)
    def test_a_later_player_is_named_by_ordinal_and_the_first_by_the_bare_name(
        self, spoken: tuple[int, str]
    ) -> None:
        flush_cache()
        first = RosterTenureFactory(player_number=1)
        entry = first.roster_entry
        name = entry.character_sheet.character.name
        number, ordinal = spoken
        later = RosterTenureFactory(roster_entry=entry, player_number=number)

        self.assertEqual(first.speaker_name, name)
        self.assertEqual(later.speaker_name, f"{ordinal} player of {name}")
        self.assertNotIn(later.player_data.account.username, later.speaker_name)
