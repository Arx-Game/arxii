"""Fuzz: where a false accusation's trail is laid, as a property (#5697, group D).

The rules, from ``world.clues.services.create_accusation_counter_clue`` (#1825, #4085):

- The trail is a lead to research, not an answer, and points at the accusation.
- It lies "in up to ``ACCUSATION_CLUE_HUB_CAP`` of the social hubs inside ``area``": never in a
  room that is no hub, and never in another region.
- "Existing placements keep their original difficulty (no silent re-difficulty on re-runs)."

A region inside another is found through the area view PostgreSQL holds, so this runs there.
"""

from __future__ import annotations

from django.test import tag
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.models import Clue, RoomClue
from world.clues.services import create_accusation_counter_clue
from world.secrets.factories import SecretFactory


@tag("postgres")
class TheTrailAFrameLeaves(HypothesisTestCase):
    @given(
        hubs=st.integers(0, 5),
        level=st.integers(0, 20),
        later=st.integers(0, 20),
    )
    @example(hubs=2, level=4, later=30)
    @example(hubs=2, level=6, later=30)
    @example(hubs=7, level=6, later=6)
    @settings(max_examples=25, deadline=None)
    def test_the_trail_lies_in_at_most_three_hubs_of_the_region_as_first_laid(
        self, hubs, level, later
    ) -> None:
        flush_cache()
        region = AreaFactory(level=AreaLevel.COUNTY)
        inside = {RoomProfileFactory(area=region, is_social_hub=True).pk for _ in range(hubs)}
        RoomProfileFactory(area=region, is_social_hub=False)
        RoomProfileFactory(area=AreaFactory(level=AreaLevel.COUNTY), is_social_hub=True)
        secret = SecretFactory()

        trail = create_accusation_counter_clue(secret, area=region, level=level)

        self.assertEqual(
            (trail.target_kind, trail.target_secret, trail.resolution_mode),
            (ClueTargetKind.SECRET, secret, ClueResolution.RESEARCH),
        )
        laid = self.placements(trail)
        self.assertEqual(len(laid), min(hubs, 3))
        self.assertLessEqual(set(laid), inside)
        self.assertLessEqual(set(laid.values()), {level})

        self.assertEqual(create_accusation_counter_clue(secret, area=region, level=later), trail)
        self.assertEqual(Clue.objects.filter(target_secret=secret).count(), 1)
        again = self.placements(trail)
        self.assertEqual({room: again[room] for room in laid}, laid)

    @staticmethod
    def placements(trail: Clue) -> dict[int, int]:
        rows = RoomClue.objects.filter(clue=trail)
        return dict(rows.values_list("room_profile_id", "detect_difficulty_level"))
