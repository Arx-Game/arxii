"""Fuzz: which line of atmosphere a room may give, as a property (#5697, group D).

The rules, from ``world.narrative.ambient_texture`` and ``AmbientEmit`` (#2988):

- "Most-specific non-empty scope wins: room > area > generic." "Existence, not eligibility,
  decides the pool": a room with a line of its own never borrows one from a wider pool.
- A line is told only in a season and a part of the day it is flagged for.
- A line that was told waits out its ``cooldown_minutes``.
- A gated line "fires only when the room's gate stat >= gate_min" and "<= gate_max".
- The choice is among the lines left, and with none left nothing is said.

The oracle works out which lines are allowed from the drawn data alone. The walk up the map
needs the area view PostgreSQL holds, so this property runs on that tier.
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.game_clock.constants import Season, TimePhase
from world.locations.constants import StatKey
from world.locations.factories import LocationValueOverrideFactory
from world.narrative.ambient_texture import select_ambient_emit
from world.narrative.factories import AmbientEmitFactory

SCOPES = ("room", "ward", "county", "generic")
levels = st.one_of(st.none(), st.integers(0, 100))

lines = st.lists(
    st.fixed_dictionaries(
        {
            "scope": st.sampled_from(SCOPES),
            "season": st.booleans(),
            "phase": st.booleans(),
            "cooldown": st.sampled_from([0, 30]),
            "told_ago": st.one_of(st.none(), st.integers(0, 60)),
            "gated": st.booleans(),
            "low": levels,
            "high": levels,
        }
    ),
    max_size=5,
)

PLAIN = {
    "scope": "generic",
    "season": True,
    "phase": True,
    "cooldown": 0,
    "told_ago": None,
    "gated": False,
    "low": None,
    "high": None,
}


def _allowed(line: dict, crime: int) -> bool:
    """The rules for one line, whatever its pool."""
    rested = line["told_ago"] is None or line["told_ago"] >= line["cooldown"]
    low_enough = not line["gated"] or line["high"] is None or crime <= line["high"]
    high_enough = not line["gated"] or line["low"] is None or crime >= line["low"]
    return all((line["season"], line["phase"], rested, low_enough, high_enough))


@tag("postgres")
class AtmosphereALineMayBeGiven(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        county = AreaFactory(level=AreaLevel.COUNTY)
        ward = AreaFactory(level=AreaLevel.WARD, parent=county)
        cls.county_pk, cls.ward_pk = county.pk, ward.pk
        cls.profile_pk = RoomProfileFactory(area=ward).pk
        flush_cache()

    @given(
        drawn=lines,
        crime=st.integers(0, 100),
        season=st.sampled_from(Season),
        phase=st.sampled_from(TimePhase),
    )
    @example([PLAIN, {**PLAIN, "scope": "room", "season": False}], 0, Season.SUMMER, TimePhase.DAY)
    @example([PLAIN, {**PLAIN, "scope": "county"}], 0, Season.SUMMER, TimePhase.DAY)
    @example(
        [{**PLAIN, "scope": "county"}, {**PLAIN, "scope": "ward"}], 0, Season.SUMMER, TimePhase.DAY
    )
    @example([{**PLAIN, "gated": True, "low": 60}], 60, Season.WINTER, TimePhase.NIGHT)
    @example([{**PLAIN, "gated": True, "low": 60}], 59, Season.WINTER, TimePhase.NIGHT)
    @example([{**PLAIN, "gated": True, "high": 20}], 21, Season.WINTER, TimePhase.NIGHT)
    @example([{**PLAIN, "cooldown": 30, "told_ago": 30}], 0, Season.SPRING, TimePhase.DUSK)
    @example([{**PLAIN, "cooldown": 30, "told_ago": 29}], 0, Season.SPRING, TimePhase.DUSK)
    def test_the_line_comes_from_the_nearest_pool_and_meets_every_rule(
        self, drawn, crime, season, phase
    ) -> None:
        profile = RoomProfile.objects.get(pk=self.profile_pk)
        LocationValueOverrideFactory(
            on_room=True, room_profile=profile, stat_key=StatKey.CRIME, value=crime
        )
        now = timezone.now()
        where = {
            "room": {"room_profile": profile},
            "ward": {"area": Area.objects.get(pk=self.ward_pk)},
            "county": {"area": Area.objects.get(pk=self.county_pk)},
            "generic": {},
        }
        pools: dict[str, list] = {scope: [] for scope in SCOPES}
        for line in drawn:
            flags = {f"in_{s.value}": (s == season) is line["season"] for s in Season}
            flags |= {f"at_{p.value}": (p == phase) is line["phase"] for p in TimePhase}
            told = line["told_ago"]
            row = AmbientEmitFactory(
                **where[line["scope"]],
                **flags,
                cooldown_minutes=line["cooldown"],
                last_fired_at=None if told is None else now - timedelta(minutes=told),
                gate_stat_key=StatKey.CRIME if line["gated"] else "",
                gate_min=line["low"],
                gate_max=line["high"],
            )
            pools[line["scope"]].append((row.pk, _allowed(line, crime)))
        nearest = next((pools[scope] for scope in SCOPES if pools[scope]), [])
        allowed = {pk for pk, may_be_told in nearest if may_be_told}

        given_line = select_ambient_emit(profile.objectdb, season=season, phase=phase, now=now)

        if allowed:
            self.assertIsNotNone(given_line)
            self.assertIn(given_line.pk, allowed)
        else:
            self.assertIsNone(given_line)

    @given(heavy_first=st.booleans())
    @settings(max_examples=2, deadline=None)
    def test_a_lines_weight_decides_how_often_it_is_given(self, heavy_first) -> None:
        """ "Relative weight in weighted-random selection": of two lines weighing 1 and
        10,000, thirty picks give the light one five times about never."""
        weights = (10_000, 1) if heavy_first else (1, 10_000)
        rows = {weight: AmbientEmitFactory(weight=weight) for weight in weights}
        room = RoomProfile.objects.get(pk=self.profile_pk).objectdb
        picks = [
            select_ambient_emit(room, season=Season.SUMMER, phase=TimePhase.DAY).pk
            for _ in range(30)
        ]
        self.assertGreater(picks.count(rows[10_000].pk), 25)
