"""Fuzz: which line of atmosphere a room may give, one property for each rule (#5697, group D).

The rules, from ``world.narrative.ambient_texture`` and ``AmbientEmit`` (#2988):

- "Most-specific non-empty scope wins: room > area > generic." "Existence, not eligibility,
  decides the pool": a room with a line of its own never borrows one from a wider pool.
- A line is told only in a season and a part of the day it is flagged for.
- A line that was told waits out its ``cooldown_minutes``.
- A gated line "fires only when the room's gate stat >= gate_min" and "<= gate_max".
- The choice is among the lines left, and with none left nothing is said.

Every expected answer is worked out from the drawn data alone. The walk up the map needs the
area view PostgreSQL holds, so these properties run on that tier.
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

# From the nearest to the widest.
SCOPES = ("room", "ward", "county", "generic")
SEASONS, PHASES = frozenset(Season), frozenset(TimePhase)
NEVER: frozenset = frozenset()
levels = st.one_of(st.none(), st.integers(0, 100))
seasons, phases = st.sampled_from(Season), st.sampled_from(TimePhase)
season_flags, phase_flags = st.frozensets(seasons), st.frozensets(phases)

# A line for anywhere, any time, with no wait and no gate.
PLAIN = {
    "scope": "generic",
    "seasons": SEASONS,
    "phases": PHASES,
    "cooldown": 0,
    "told_ago": None,
    "gate": "",
    "low": None,
    "high": None,
}
lines = st.lists(
    st.fixed_dictionaries(
        {
            "scope": st.sampled_from(SCOPES),
            "seasons": season_flags,
            "phases": phase_flags,
            "cooldown": st.sampled_from([0, 30]),
            "told_ago": st.one_of(st.none(), st.integers(0, 60)),
            "gate": st.sampled_from(["", StatKey.CRIME]),
            "low": levels,
            "high": levels,
        }
    ),
    max_size=5,
)


def _rested(line: dict) -> bool:
    return line["told_ago"] is None or line["told_ago"] >= line["cooldown"]


def _in_band(level: int, low: int | None, high: int | None) -> bool:
    return (low is None or level >= low) and (high is None or level <= high)


@tag("postgres")
class AtmosphereALineMayBeGiven(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        county = AreaFactory(level=AreaLevel.COUNTY)
        ward = AreaFactory(level=AreaLevel.WARD, parent=county)
        cls.county_pk, cls.ward_pk = county.pk, ward.pk
        cls.profile_pk = RoomProfileFactory(area=ward).pk
        flush_cache()

    def line_given(
        self,
        drawn: list[dict],
        *,
        season: Season = Season.SUMMER,
        phase: TimePhase = TimePhase.DAY,
        stats: dict[StatKey, int] | None = None,
    ) -> int | None:
        """Author the ``drawn`` lines and say which of them the room gives, by its place."""
        profile = RoomProfile.objects.get(pk=self.profile_pk)
        for stat, value in (stats or {}).items():
            LocationValueOverrideFactory(
                on_room=True, room_profile=profile, stat_key=stat, value=value
            )
        now = timezone.now()
        where = {
            "room": {"room_profile": profile},
            "ward": {"area": Area.objects.get(pk=self.ward_pk)},
            "county": {"area": Area.objects.get(pk=self.county_pk)},
            "generic": {},
        }
        places = {}
        for place, line in enumerate(drawn):
            told = line["told_ago"]
            row = AmbientEmitFactory(
                **where[line["scope"]],
                **{f"in_{s.value}": s in line["seasons"] for s in Season},
                **{f"at_{p.value}": p in line["phases"] for p in TimePhase},
                cooldown_minutes=line["cooldown"],
                last_fired_at=None if told is None else now - timedelta(minutes=told),
                gate_stat_key=line["gate"],
                gate_min=line["low"],
                gate_max=line["high"],
            )
            places[row.pk] = place
        row = select_ambient_emit(profile.objectdb, season=season, phase=phase, now=now)
        return None if row is None else places[row.pk]

    @given(drawn=st.lists(st.tuples(st.sampled_from(SCOPES), st.booleans()), max_size=5))
    @example([("generic", True)])
    @example([("generic", True), ("room", True)])
    @example([("generic", True), ("ward", True)])
    @example([("generic", True), ("ward", True), ("room", True)])
    @example([("generic", True), ("county", True)])
    @example([("county", True), ("ward", True)])
    @example([("generic", True), ("room", False)])
    @settings(max_examples=25, deadline=None)
    def test_the_line_comes_from_the_nearest_pool_that_has_any(self, drawn) -> None:
        """Each line is somewhere on the map, and in season or not."""
        nearest = min((SCOPES.index(scope) for scope, _ in drawn), default=None)
        allowed = {
            place
            for place, (scope, in_season) in enumerate(drawn)
            if in_season and SCOPES.index(scope) == nearest
        }

        place = self.line_given(
            [
                {**PLAIN, "scope": scope, "seasons": SEASONS if in_season else NEVER}
                for scope, in_season in drawn
            ]
        )

        self.assertIn(place, allowed or {None})

    @given(flagged_seasons=season_flags, flagged_phases=phase_flags, season=seasons, phase=phases)
    @example(NEVER, PHASES, Season.SUMMER, TimePhase.DAY)
    @example(SEASONS, NEVER, Season.SUMMER, TimePhase.DAY)
    @example(SEASONS, PHASES, Season.WINTER, TimePhase.NIGHT)
    @settings(max_examples=25, deadline=None)
    def test_a_line_is_told_only_in_its_seasons_and_parts_of_the_day(
        self, flagged_seasons, flagged_phases, season, phase
    ) -> None:
        line = {**PLAIN, "seasons": flagged_seasons, "phases": flagged_phases}

        place = self.line_given([line], season=season, phase=phase)

        in_time = season in flagged_seasons and phase in flagged_phases
        self.assertEqual(place, 0 if in_time else None)

    @given(cooldown=st.integers(0, 60), told_ago=st.one_of(st.none(), st.integers(0, 60)))
    @example(30, 5)
    @example(30, 29)
    @example(30, 30)
    @example(30, 45)
    @example(60, None)
    @settings(max_examples=25, deadline=None)
    def test_a_line_that_was_told_waits_out_its_cooldown(self, cooldown, told_ago) -> None:
        place = self.line_given([{**PLAIN, "cooldown": cooldown, "told_ago": told_ago}])

        rested = told_ago is None or told_ago >= cooldown
        self.assertEqual(place, 0 if rested else None)

    @given(
        gate=st.sampled_from(["", StatKey.CRIME, StatKey.ORDER]),
        level=st.integers(0, 100),
        low=levels,
        high=levels,
    )
    @example(StatKey.CRIME, 10, 60, None)
    @example(StatKey.CRIME, 59, 60, None)
    @example(StatKey.CRIME, 60, 60, None)
    @example(StatKey.ORDER, 90, None, 20)
    @example(StatKey.ORDER, 21, None, 20)
    @example(StatKey.ORDER, 20, None, 20)
    @example("", 10, None, None)
    @example("", 10, 60, 90)
    @settings(max_examples=25, deadline=None)
    def test_a_gated_line_is_told_only_while_the_room_is_in_its_band(
        self, gate, level, low, high
    ) -> None:
        """A line with no gate is told whatever the room is like."""
        stats = {gate or StatKey.CRIME: level}

        place = self.line_given([{**PLAIN, "gate": gate, "low": low, "high": high}], stats=stats)

        self.assertEqual(place, 0 if not gate or _in_band(level, low, high) else None)

    @given(drawn=lines, crime=st.integers(0, 100), season=seasons, phase=phases)
    @settings(max_examples=25, deadline=None)
    def test_every_rule_holds_at_once(self, drawn, crime, season, phase) -> None:
        nearest = min((SCOPES.index(line["scope"]) for line in drawn), default=None)
        allowed = {
            place
            for place, line in enumerate(drawn)
            if SCOPES.index(line["scope"]) == nearest
            and season in line["seasons"]
            and phase in line["phases"]
            and _rested(line)
            and (not line["gate"] or _in_band(crime, line["low"], line["high"]))
        }

        place = self.line_given(drawn, season=season, phase=phase, stats={StatKey.CRIME: crime})

        self.assertIn(place, allowed or {None})

    @given(heavy_first=st.booleans())
    @example(True)
    @example(False)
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
