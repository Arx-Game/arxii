"""Fuzz: what a room reads off the places it stands in, and off its deeds and grants.

A chamber stands in a building, the building in a ward, the ward in a barony, and a shed in no
area at all. Each property
writes rows on those places in any arrangement and compares every reader with a walk outward
from the nearest place. The rules are the ones the code and the ADRs state in words:

- A fixed value: "Most-specific override wins" and "all modifiers are ignored"
  (``LocationValueOverride``). With none, the value is "the sum of every modifier" plus "the
  per-stat default (or 0 for resonance), clamped to stat bounds" (``LocationValueModifier``).
- A modifier over time: "Returns 0 once the modifier has crossed its original sign" and
  "decay/growth advances in whole points" (``current_value``). The daily sweep deletes the
  rows "whose current_value() has decayed to zero" (``cleanup_decayed_modifiers``).
- A deed: "Most-specific wins: room-level beats area-level; among areas, smallest level wins",
  and an ended deed never counts (``effective_owner``).
- A grant: every running grant on the room or on an area above it counts, "a persona can hold
  one directly and another through an organization, so the answer is the MAXIMUM rung they
  hold" (``role_at``), the deed "outranks any grant" (ADR-0305), and somebody who left or was
  exiled from an organization holds nothing through it (#3901).
- Art: a room's own thumbnail "always wins outright", then "the nearest ``Area.art``"
  (``resolve_area_art``, #3477).

The readers that answer for many rooms are held to the same answer as the readers for one. A
room with no profile stands nowhere: it reads the defaults, nobody owns it and nobody holds a
grant there.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from io import StringIO
from itertools import combinations, product

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError
from django.db.transaction import atomic
from django.test import SimpleTestCase, tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory, MediaFactory, RoomProfileFactory
from evennia_extensions.models import Media, ObjectDisplayData, RoomProfile
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.areas.positioning.models import Position, PositionShelter
from world.areas.positioning.services import (
    add_blueprint_position,
    create_blueprint,
    instantiate_blueprint,
    place_in_position,
)
from world.conditions.factories import DamageTypeFactory
from world.conditions.models import DamageType
from world.locations.constants import (
    STAT_DEFAULTS,
    HolderType,
    KeyType,
    LocationParentType,
    LocationRole,
    StatKey,
)
from world.locations.models import (
    LocationOwnership,
    LocationStatBound,
    LocationTenancy,
    LocationValueModifier,
    LocationValueOverride,
)
from world.locations.services import (
    RoomEditError,
    TenancyGrantNotPermitted,
    area_stat_total,
    can_grant,
    cleanup_decayed_modifiers,
    current_tenants,
    effective_owner,
    effective_owner_for_area,
    effective_owners_for_rooms,
    effective_value,
    effective_values_for_rooms,
    end_room_tenancy,
    end_tenancy,
    grant_tenancy,
    has_standing,
    hazard_is_covered,
    hazard_is_covered_for,
    is_owner,
    ownership_for,
    ownership_history_for,
    resolve_area_art,
    role_at,
    set_room_display_data,
    set_room_stat_modifier,
    tenancies_for,
    tenancies_for_rooms,
    tenancy_history_for,
    transfer_ownership,
    upsert_room_resonance_modifier,
)
from world.locations.tasks import decayed_modifier_cleanup_task
from world.magic.factories import ResonanceFactory
from world.magic.models import Resonance
from world.scenes.factories import PersonaFactory
from world.scenes.models import Persona
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import Organization

CHAMBER, BUILDING, WARD, BARONY, ELSEWHERE = "chamber", "building", "ward", "barony", "elsewhere"
SHED = "shed"
#: The places a row can be written on. ``ELSEWHERE`` is a second building in the same ward, and
#: ``SHED`` a room in no area at all.
PLACES = (CHAMBER, BUILDING, WARD, BARONY, ELSEWHERE, SHED)
#: The rooms that are read, each with the places it stands in, the nearest first.
STANDS_IN: dict[str, tuple[str, ...]] = {
    CHAMBER: (CHAMBER, BUILDING, WARD, BARONY),
    "yard": (WARD, BARONY),
    SHED: (SHED,),
    "no profile": (),
}

#: Each area with itself and the areas above it, the nearest first.
AREA_STANDS_IN: dict[str, tuple[str, ...]] = {
    BUILDING: (BUILDING, WARD, BARONY),
    ELSEWHERE: (ELSEWHERE, WARD, BARONY),
    WARD: (WARD, BARONY),
    BARONY: (BARONY,),
}

places = st.sampled_from(PLACES)
amounts = st.integers(-150, 150)
#: Two keys on each axis, so a row under another key is always in reach of a wrong reader.
keys = st.integers(0, 1)


class PlacesCase(HypothesisTestCase):
    """The barony with its ward, two buildings and four rooms. Each example writes its own rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        barony = AreaFactory(level=AreaLevel.BARONY)
        ward = AreaFactory(level=AreaLevel.WARD, parent=barony)
        building = AreaFactory(level=AreaLevel.BUILDING, parent=ward)
        elsewhere = AreaFactory(level=AreaLevel.BUILDING, parent=ward)
        cls.area_pks = {
            BARONY: barony.pk,
            WARD: ward.pk,
            BUILDING: building.pk,
            ELSEWHERE: elsewhere.pk,
        }
        bare = RoomProfileFactory(area=None)
        cls.room_pks = {
            CHAMBER: RoomProfileFactory(area=building).pk,
            "yard": RoomProfileFactory(area=ward).pk,
            SHED: RoomProfileFactory(area=None).pk,
            "no profile": bare.pk,
        }
        bare.delete()
        cls.make_more()
        flush_cache()

    @classmethod
    def make_more(cls) -> None:
        """Anything else one property needs built once."""

    def setup_example(self) -> None:
        super().setup_example()
        flush_cache()

    def room(self, name: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pks[name])

    @property
    def rooms(self) -> dict[str, ObjectDB]:
        return {name: self.room(name) for name in STANDS_IN}

    def at(self, place: str) -> dict[str, object]:
        """The columns that put a row on ``place``."""
        if place in self.room_pks:
            return {
                "parent_type": LocationParentType.ROOM,
                "area": None,
                "room_profile": RoomProfile.objects.get(pk=self.room_pks[place]),
            }
        return {
            "parent_type": LocationParentType.AREA,
            "area": Area.objects.get(pk=self.area_pks[place]),
            "room_profile": None,
        }


class ARoomReadsTheNearestFixedValueOrTheSum(PlacesCase):
    @classmethod
    def make_more(cls) -> None:
        cls.resonance_pks = [ResonanceFactory().pk, ResonanceFactory().pk]
        cls.damage_pks = [DamageTypeFactory().pk, DamageTypeFactory().pk]

    def key_columns(self, axis: str, key: int) -> dict[str, object]:
        """What the rows of one key of one axis carry."""
        if axis == KeyType.STAT:
            return {"key_type": axis, "stat_key": (StatKey.TRAFFIC, StatKey.LIGHTING)[key]}
        if axis == KeyType.RESONANCE:
            row = Resonance.objects.get(pk=self.resonance_pks[key])
            return {"key_type": axis, "stat_key": "", "resonance": row}
        row = DamageType.objects.get(pk=self.damage_pks[key])
        return {"key_type": axis, "stat_key": "", "damage_type": row}

    @settings(max_examples=30, deadline=None)
    @given(
        axis=st.sampled_from(KeyType.values),
        fixed=st.dictionaries(st.tuples(places, keys), amounts, max_size=4),
        modifiers=st.lists(st.tuples(places, keys, amounts), max_size=6),
    )
    # A fixed value on the room beats one on its area, and no modifier moves it.
    @example(
        axis=KeyType.STAT,
        fixed={(CHAMBER, 0): 5, (BUILDING, 0): 40},
        modifiers=[(CHAMBER, 0, 30)],
    )
    # Two modifiers on one place add up, and one place away they still do.
    @example(axis=KeyType.STAT, fixed={}, modifiers=[(WARD, 0, 20), (WARD, 0, 15), (CHAMBER, 0, 2)])
    # The nearer of two areas wins.
    @example(axis=KeyType.STAT, fixed={(BARONY, 0): 90, (WARD, 0): 20}, modifiers=[])
    # The sum passes each end of a stat's bounds, and a fixed value does too.
    @example(axis=KeyType.STAT, fixed={(BUILDING, 1): 150}, modifiers=[(WARD, 0, 150)])
    @example(axis=KeyType.STAT, fixed={}, modifiers=[(WARD, 0, -150), (CHAMBER, 1, -150)])
    # A fixed value answers for the other two kinds of key as well, whatever adds up beside it.
    @example(
        axis=KeyType.RESONANCE,
        fixed={(CHAMBER, 0): 5, (WARD, 0): 40},
        modifiers=[(CHAMBER, 0, 30), (BUILDING, 0, 7)],
    )
    @example(
        axis=KeyType.DAMAGE_TYPE,
        fixed={(CHAMBER, 0): 0, (BUILDING, 1): 3},
        modifiers=[(CHAMBER, 0, 30), (WARD, 1, -9)],
    )
    # A resonance has no bounds.
    @example(axis=KeyType.RESONANCE, fixed={}, modifiers=[(CHAMBER, 0, 150), (BARONY, 0, 150)])
    def test_the_nearest_fixed_value_wins_and_otherwise_the_modifiers_add_up(
        self,
        axis: str,
        fixed: dict[tuple[str, int], int],
        modifiers: list[tuple[str, int, int]],
    ) -> None:
        for (place, key), value in fixed.items():
            LocationValueOverride.objects.create(
                **self.at(place), **self.key_columns(axis, key), value=value
            )
        for place, key, value in modifiers:
            LocationValueModifier.objects.create(
                **self.at(place), **self.key_columns(axis, key), value=value
            )

        for key in (0, 1):
            expected = {
                name: self.expected(axis, key, stands_in, fixed, modifiers)
                for name, stands_in in STANDS_IN.items()
            }
            columns = self.key_columns(axis, key)
            if axis == KeyType.STAT:
                asked, many = {"stat_key": columns["stat_key"]}, {"stat_keys": [*StatKey]}
            elif axis == KeyType.RESONANCE:
                asked = {"resonance": columns["resonance"]}
                many = {"resonances": list(Resonance.objects.filter(pk__in=self.resonance_pks))}
            else:
                asked, many = {"damage_type": columns["damage_type"]}, None
            rooms = self.rooms
            self.assertEqual(
                {name: effective_value(room, **asked) for name, room in rooms.items()}, expected
            )
            if many is None:
                # "any positive value covers" (``hazard_is_covered``).
                self.assertEqual(
                    {name: hazard_is_covered(room, **asked) for name, room in rooms.items()},
                    {name: value > 0 for name, value in expected.items()},
                )
                continue
            (asked_key,) = asked.values()
            answers = effective_values_for_rooms(rooms.values(), **many)
            self.assertEqual(
                {name: answers[room.pk][asked_key] for name, room in rooms.items()}, expected
            )

    def expected(
        self,
        axis: str,
        key: int,
        stands_in: tuple[str, ...],
        fixed: dict[tuple[str, int], int],
        modifiers: list[tuple[str, int, int]],
    ) -> int:
        """The rule, walked outward from the nearest place."""
        value = sum(
            amount for place, row_key, amount in modifiers if row_key == key and place in stands_in
        )
        if axis == KeyType.STAT:
            value += STAT_DEFAULTS[(StatKey.TRAFFIC, StatKey.LIGHTING)[key]]
        for place in stands_in:
            if (place, key) in fixed:
                value = fixed[place, key]
                break
        if axis != KeyType.STAT:
            return value
        bound = LocationStatBound.objects.get(stat_key=(StatKey.TRAFFIC, StatKey.LIGHTING)[key])
        return sorted((bound.minimum, value, bound.maximum))[1]


def _moved(value: int, change: int, hours: int) -> int:
    """What a modifier reads ``hours`` after it was written, from the words of its rule.

    ``change`` points a day, in whole points: a part of a point has not happened yet
    ("truncated toward zero"). A value that has crossed zero, or that started
    there, is nothing.
    """
    points = abs(change) * hours // 24
    now = value + points if change > 0 else value - points
    return 0 if value == 0 or (now > 0) != (value > 0) else now


class AModifierOverTime(SimpleTestCase):
    """``current_value`` on a row that was never saved: the rule needs no database."""

    @given(
        value=st.integers(-1_000, 1_000),
        change=st.integers(-50, 50),
        quarters=st.integers(0, 240),
    )
    # Half a day at one a day is no change, and at two a day it is one point.
    @example(value=10, change=-1, quarters=2)
    @example(value=10, change=-2, quarters=2)
    # It reaches nothing and stays there, from either side.
    @example(value=10, change=-1, quarters=40)
    @example(value=-10, change=1, quarters=44)
    @example(value=0, change=5, quarters=120)
    def test_it_moves_in_whole_points_and_stops_at_nothing(
        self, value: int, change: int, quarters: int
    ) -> None:
        applied = datetime(2026, 1, 1, 12, tzinfo=UTC)
        row = LocationValueModifier(value=value, change_per_day=change, applied_at=applied)
        hours = quarters * 6
        self.assertEqual(
            row.current_value(now=applied + timedelta(hours=hours)), _moved(value, change, hours)
        )


class WhatFadesIsReadAsItIsNow(PlacesCase):
    @tag("regression")
    @settings(max_examples=25, deadline=None)
    @given(
        rows=st.lists(
            st.tuples(places, st.integers(-40, 40), st.integers(-10, 10), st.integers(0, 30)),
            max_size=6,
        ),
        by_hand=st.booleans(),
    )
    # A faded row goes, one with a point left stays, and one that never changes stays at 0.
    @example(
        rows=[(WARD, 10, -1, 10), (WARD, 11, -1, 10), (CHAMBER, 0, 0, 30), (CHAMBER, -5, 1, 9)],
        by_hand=False,
    )
    @example(rows=[(WARD, 5, -1, 30), (WARD, 20, -1, 3)], by_hand=True)
    def test_an_area_counts_what_is_left_and_the_sweep_takes_the_rest(
        self, rows: list[tuple[str, int, int, int]], by_hand: bool
    ) -> None:
        """Regression for #5677. ``area_stat_total`` counted a fading row at full strength until
        the sweep deleted it, though "read-side computes the current value"."""
        written = {}
        left = dict.fromkeys(PLACES, 0)
        for place, value, change, days in rows:
            row = LocationValueModifier.objects.create(
                **self.at(place),
                stat_key=StatKey.CRIME,
                value=value,
                change_per_day=change,
                # An hour past the day, so the clock never sits on the edge of a step.
                applied_at=timezone.now() - timedelta(days=days, hours=1),
            )
            written[row.pk] = change == 0 or _moved(value, change, days * 24) != 0
            left[place] += _moved(value, change, days * 24)

        for area, stands_in in AREA_STANDS_IN.items():
            self.assertEqual(
                area_stat_total(Area.objects.get(pk=self.area_pks[area]), StatKey.CRIME),
                sum(left[place] for place in stands_in),
                area,
            )

        crime = {
            name: STAT_DEFAULTS[StatKey.CRIME] + sum(left[place] for place in stands_in)
            for name, stands_in in STANDS_IN.items()
        }
        bound = LocationStatBound.objects.get(stat_key=StatKey.CRIME)
        crime = {
            name: sorted((bound.minimum, points, bound.maximum))[1]
            for name, points in crime.items()
        }
        rooms = self.rooms
        self.assertEqual(
            {name: effective_value(room, stat_key=StatKey.CRIME) for name, room in rooms.items()},
            crime,
        )
        many = effective_values_for_rooms(rooms.values(), stat_keys=[StatKey.CRIME])
        self.assertEqual(
            {name: many[room.pk][StatKey.CRIME] for name, room in rooms.items()}, crime
        )

        kept = {pk for pk, stays in written.items() if stays}
        gone = len(written) - len(kept)
        if by_hand:
            told = StringIO()
            call_command("cleanup_decayed_modifiers", stdout=told)
            self.assertIn(f"Deleted {gone} ", told.getvalue())
        else:
            with self.assertLogs("world.locations.tasks", level="INFO") as log:
                decayed_modifier_cleanup_task()
            self.assertIn(f" {gone} decayed modifiers deleted", log.output[0])
        self.assertEqual(set(LocationValueModifier.objects.values_list("pk", flat=True)), kept)

        # Asked for a later day, the sweep judges what is left by that day.
        later = 400
        fade_by_then = sum(
            change != 0
            and _moved(value, change, days * 24) != 0
            and _moved(value, change, (days + later) * 24) == 0
            for _place, value, change, days in rows
        )
        self.assertEqual(
            cleanup_decayed_modifiers(now=timezone.now() + timedelta(days=later)), fade_by_then
        )


#: The ladder of ADR-0305, lowest first; each rung includes the ones below it. A deed is
#: above them all.
LADDER = (LocationRole.GUEST, LocationRole.TENANT, LocationRole.TRUSTEE)
OWNER = len(LADDER)

YSMAY, HOUSE, GUILD = "ysmay", "the house", "the guild"
#: Everybody whose standing is read, and the holders each of them stands on a row through.
#: The house's member is a second face of Ysmay's own character. Neither face stands on what
#: the other one holds, because the household has never been told they are one person.
HOLDS_THROUGH: dict[str, tuple[str, ...]] = {
    YSMAY: (YSMAY,),
    "member": (HOUSE, GUILD),
    "left the house": (),
    "exiled from the house": (),
    "stranger": (GUILD,),
}
holders = st.sampled_from([YSMAY, HOUSE, GUILD])


class HoldersCase(PlacesCase):
    """Ysmay, and a house whose one member is her second face, with a past member and an exile.

    Her second face is also in a guild, with somebody who is a stranger to the house.
    """

    @classmethod
    def make_more(cls) -> None:
        ysmay = PersonaFactory()
        house, guild = OrganizationFactory(), OrganizationFactory()
        people = {
            YSMAY: ysmay,
            "member": PersonaFactory(character_sheet=ysmay.character_sheet),
            "left the house": PersonaFactory(),
            "exiled from the house": PersonaFactory(),
            "stranger": PersonaFactory(),
        }
        gone = timezone.now() - timedelta(days=1)
        for name, ended in (
            ("member", {}),
            ("left the house", {"left_at": gone}),
            ("exiled from the house", {"left_at": gone, "exiled_at": gone}),
        ):
            OrganizationMembershipFactory(organization=house, persona=people[name], **ended)
        for name in ("member", "stranger"):
            OrganizationMembershipFactory(organization=guild, persona=people[name])
        cls.people_pks = {name: persona.pk for name, persona in people.items()}
        cls.organization_pks = {HOUSE: house.pk, GUILD: guild.pk}

    def persona(self, name: str) -> Persona:
        return Persona.objects.get(pk=self.people_pks[name])

    def holder(self, name: str, *, kind: str, persona: str, organization: str) -> dict[str, object]:
        """The columns that name ``name`` as a row's holder, under that model's column names."""
        if name in self.organization_pks:
            held_by = Organization.objects.get(pk=self.organization_pks[name])
            return {kind: HolderType.ORGANIZATION, persona: None, organization: held_by}
        return {kind: HolderType.PERSONA, persona: self.persona(name), organization: None}

    def deed(self, place: str, holder: str, **columns: object) -> LocationOwnership:
        return LocationOwnership.objects.create(
            **self.at(place),
            **self.holder(
                holder,
                kind="holder_type",
                persona="holder_persona",
                organization="holder_organization",
            ),
            **columns,
        )

    def grant(self, place: str, holder: str, **columns: object) -> LocationTenancy:
        return LocationTenancy.objects.create(
            **self.at(place),
            **self.holder(
                holder,
                kind="tenant_type",
                persona="tenant_persona",
                organization="tenant_organization",
            ),
            **columns,
        )


def row_pk(row: LocationOwnership | None) -> int | None:
    return row.pk if row else None


class ARoomAnswersToItsNearestDeedAndEveryGrant(HoldersCase):
    @settings(max_examples=30, deadline=None)
    @given(
        deeds=st.dictionaries(places, holders, max_size=4),
        ended_deeds=st.lists(st.tuples(places, holders), max_size=2),
        grants=st.lists(
            st.tuples(
                places,
                holders,
                st.sampled_from(LADDER),
                st.sampled_from(["never", "tomorrow", "yesterday"]),
            ),
            max_size=5,
        ),
    )
    # A deed on the room beats one on its area; an ended deed on the room beats nothing.
    @example(deeds={CHAMBER: YSMAY, BUILDING: HOUSE}, ended_deeds=[], grants=[])
    @example(deeds={WARD: HOUSE, BARONY: YSMAY}, ended_deeds=[(CHAMBER, YSMAY)], grants=[])
    # A room in no area has the deed and the grants written on it alone.
    @example(deeds={SHED: HOUSE}, ended_deeds=[], grants=[(SHED, YSMAY, LADDER[0], "never")])
    # A member of two organizations stands through both, and each other member through one.
    @example(
        deeds={},
        ended_deeds=[],
        grants=[
            (CHAMBER, HOUSE, LocationRole.GUEST, "never"),
            (CHAMBER, GUILD, LocationRole.TENANT, "never"),
        ],
    )
    # The highest of several grants, one of them held through the house, one run out.
    @example(
        deeds={},
        ended_deeds=[],
        grants=[
            (CHAMBER, YSMAY, LocationRole.GUEST, "never"),
            (WARD, YSMAY, LocationRole.TENANT, "tomorrow"),
            (CHAMBER, YSMAY, LocationRole.TRUSTEE, "yesterday"),
            (BUILDING, HOUSE, LocationRole.TRUSTEE, "never"),
        ],
    )
    def test_who_owns_a_room_and_what_each_person_may_do_there(
        self,
        deeds: dict[str, str],
        ended_deeds: list[tuple[str, str]],
        grants: list[tuple[str, str, str, str]],
    ) -> None:
        now = timezone.now()
        ends = {
            "never": None,
            "tomorrow": now + timedelta(days=1),
            "yesterday": now - timedelta(days=1),
        }
        for place, holder in ended_deeds:
            self.deed(place, holder, ended_at=now - timedelta(days=1))
        deed_pks = {place: self.deed(place, holder).pk for place, holder in deeds.items()}
        running = [
            (self.grant(place, holder, kind=kind, ends_at=ends[ending]).pk, place, holder, kind)
            for place, holder, kind, ending in grants
        ]
        running = [
            row
            for row, (*_grant, ending) in zip(running, grants, strict=True)
            if ending != "yesterday"
        ]

        chamber = self.room(CHAMBER)
        self.assertIsNone(role_at(None, chamber))
        self.assertFalse(has_standing(None, chamber))
        with self.assertRaises(RoomEditError):
            set_room_display_data(room=chamber, name="Ghostwritten")
        self.assertFalse(ObjectDisplayData.objects.filter(object=chamber).exists())
        rooms = self.rooms
        owners = effective_owners_for_rooms(rooms.values())
        tenancies = tenancies_for_rooms(rooms.values())
        for name, room in rooms.items():
            stands_in = STANDS_IN[name]
            owned_from = next((place for place in stands_in if place in deeds), None)
            deed_pk = deed_pks.get(owned_from)
            self.assertEqual(row_pk(effective_owner(room)), deed_pk, name)
            self.assertEqual(row_pk(owners[room.pk]), deed_pk, name)

            here = [row for row in running if row[1] in stands_in]
            here_pks = sorted(row[0] for row in here)
            self.assertEqual(sorted(row.pk for row in current_tenants(room)), here_pks, name)
            self.assertEqual(sorted(row.pk for row in tenancies[room.pk]), here_pks, name)

            for person, through in HOLDS_THROUGH.items():
                rungs = [
                    LADDER.index(kind) for _pk, _place, holder, kind in here if holder in through
                ]
                if deeds.get(owned_from) in through:
                    rungs.append(OWNER)
                rung = max(rungs, default=None)
                persona = self.persona(person)
                self.assertEqual(role_at(persona, room), rung, (name, person))
                self.assertEqual(is_owner(persona, room), rung == OWNER, (name, person))
                held = row_pk(ownership_for(persona, room))
                self.assertEqual(held, deed_pk if rung == OWNER else None, (name, person))
                self.assertEqual(
                    sorted(row.pk for row in tenancies_for(persona, room)),
                    sorted(pk for pk, _place, holder, _kind in here if holder in through),
                    (name, person),
                )
                self.assertEqual(
                    [has_standing(persona, room, at_least=kind) for kind in LADDER],
                    [rung is not None and rung >= needed for needed in range(len(LADDER))],
                    (name, person),
                )
        self.assertIsNone(effective_owner_for_area(None))
        for place, above in AREA_STANDS_IN.items():
            owned_from = next((area for area in above if area in deeds), None)
            row = effective_owner_for_area(Area.objects.get(pk=self.area_pks[place]))
            self.assertEqual(row_pk(row), deed_pks.get(owned_from), place)


class ThePastOfAPlaceStaysOnRecord(HoldersCase):
    """``transfer_ownership`` "ends the current active row (if any) and creates a new row", and
    both histories list "ALL" of a place's rows, "active and ended", oldest first."""

    @settings(max_examples=30, deadline=None)
    @given(
        acts=st.lists(
            st.tuples(
                st.sampled_from(["deed", "grant", "end a grant"]),
                places,
                holders,
                st.integers(0, 5),
            ),
            max_size=8,
        )
    )
    # The later row can carry the earlier day, and two rows can share one.
    @example(
        acts=[
            ("deed", WARD, YSMAY, 3),
            ("deed", WARD, HOUSE, 1),
            ("deed", WARD, YSMAY, 1),
            ("deed", CHAMBER, YSMAY, 2),
        ]
    )
    @example(
        acts=[
            ("grant", CHAMBER, YSMAY, 2),
            ("grant", CHAMBER, HOUSE, 0),
            ("grant", CHAMBER, HOUSE, 2),
            ("end a grant", CHAMBER, YSMAY, 4),
            ("end a grant", CHAMBER, YSMAY, 5),
        ]
    )
    def test_a_deed_passes_whole_and_nothing_is_forgotten(
        self, acts: list[tuple[str, str, str, int]]
    ) -> None:
        start = timezone.now() - timedelta(days=100)
        #: Each place's deeds and grants as ``[when it began, row, when it ended]``, as written.
        deeds: dict[str, list[list]] = {place: [] for place in PLACES}
        grants: dict[str, list[list]] = {place: [] for place in PLACES}
        for act, place, holder, day in acts:
            when = start + timedelta(days=day)
            where = {key: row for key, row in self.at(place).items() if key != "parent_type"}
            organization = Organization.objects.filter(pk=self.organization_pks.get(holder)).first()
            persona = self.persona(holder) if organization is None else None
            if act == "deed":
                row = transfer_ownership(
                    **where,
                    to_persona=persona,
                    to_organization=organization,
                    transferred_at=when,
                )
                if deeds[place]:
                    deeds[place][-1][2] = when
                deeds[place].append([when, row.pk, None])
            elif act == "grant":
                row = grant_tenancy(
                    **where,
                    kind=LocationRole.TENANT,
                    tenant_persona=persona,
                    tenant_organization=organization,
                )
                row.started_at = when
                row.save(update_fields=["started_at"])
                grants[place].append([when, row.pk, None])
            elif grants[place]:
                # "Re-calling on an already-ended tenancy overwrites" the end.
                first = grants[place][0]
                end_tenancy(LocationTenancy.objects.get(pk=first[1]), ended_at=when)
                first[2] = when

        for place in PLACES:
            where = {key: row for key, row in self.at(place).items() if key != "parent_type"}
            # Oldest first, and of two rows from one moment the one written first.
            self.assertEqual(
                [[row.acquired_at, row.pk, row.ended_at] for row in ownership_history_for(**where)],
                sorted(deeds[place], key=lambda row: row[:2]),
            )
            self.assertEqual(
                [[row.started_at, row.pk, row.ends_at] for row in tenancy_history_for(**where)],
                sorted(grants[place], key=lambda row: row[:2]),
            )


class APlaceHasOneFixedValueToAKeyAndOneOwner(HoldersCase):
    """The database holds "one stat-keyed override per (area, stat_key)", and the same for a
    resonance and a room, and "at most one *active* owner" of a place."""

    @classmethod
    def make_more(cls) -> None:
        super().make_more()
        cls.resonance_pks = {name: ResonanceFactory().pk for name in ("copperi", "predari")}

    def key_columns(self, key: str) -> dict[str, object]:
        if key in StatKey.values:
            return {"key_type": KeyType.STAT, "stat_key": key}
        resonance = Resonance.objects.get(pk=self.resonance_pks[key])
        return {"key_type": KeyType.RESONANCE, "stat_key": "", "resonance": resonance}

    @settings(max_examples=25, deadline=None)
    @given(
        fixed=st.lists(
            st.tuples(
                places, st.sampled_from([StatKey.CRIME, StatKey.NOISE, "copperi", "predari"])
            ),
            max_size=6,
        ),
        deeds=st.lists(st.tuples(places, holders, st.booleans()), max_size=5),
    )
    @example(
        fixed=[(WARD, StatKey.CRIME), (WARD, StatKey.NOISE), (WARD, StatKey.CRIME)],
        deeds=[(WARD, YSMAY, True), (WARD, HOUSE, False), (WARD, YSMAY, False)],
    )
    @example(
        fixed=[(CHAMBER, "copperi"), (CHAMBER, "predari"), (CHAMBER, "copperi")],
        deeds=[(CHAMBER, YSMAY, False), (CHAMBER, HOUSE, True), (CHAMBER, HOUSE, False)],
    )
    def test_a_second_one_is_refused(
        self, fixed: list[tuple[str, str]], deeds: list[tuple[str, str, bool]]
    ) -> None:
        taken: set[object] = set()
        for place, key in fixed:
            with self.refused_if((place, key) in taken):
                LocationValueOverride.objects.create(
                    **self.at(place), **self.key_columns(key), value=1
                )
            taken.add((place, key))
        for place, holder, ended in deeds:
            with self.refused_if(not ended and place in taken):
                self.deed(place, holder, ended_at=timezone.now() if ended else None)
            if not ended:
                taken.add(place)

    @contextmanager
    def refused_if(self, refused: bool) -> Iterator[None]:
        with self.assertRaises(IntegrityError) if refused else nullcontext(), atomic():
            yield


class WhoMayGiveAndTakeBack(HoldersCase):
    """ADR-0305: "a GUEST grant needs Tenant-or-above, a TENANT grant needs Trustee-or-above,
    and a TRUSTEE grant is the owner's alone"; no granter at all is the system's own act. A
    grant ends when "the holder departs", when "the owner ends anything", and otherwise only
    for "the row's ``granted_by``" who "still clears" the rung."""

    #: The rung each kind of grant asks of whoever gives it.
    NEEDS = {
        LocationRole.GUEST: LADDER.index(LocationRole.TENANT),
        LocationRole.TENANT: LADDER.index(LocationRole.TRUSTEE),
        LocationRole.TRUSTEE: OWNER,
    }

    def stand(self, rung: int | None) -> None:
        """Give Ysmay ``rung`` in the chamber: a deed, a grant or nothing."""
        if rung == OWNER:
            self.deed(CHAMBER, YSMAY)
        elif rung is not None:
            self.grant(CHAMBER, YSMAY, kind=LADDER[rung])

    @settings(max_examples=30, deadline=None)
    @given(
        rung=st.sampled_from([None, 0, 1, 2, OWNER]),
        kind=st.sampled_from(LADDER),
        place=st.sampled_from([CHAMBER, BUILDING]),
    )
    @example(rung=1, kind=LocationRole.TENANT, place=CHAMBER)
    @example(rung=2, kind=LocationRole.TRUSTEE, place=CHAMBER)
    @example(rung=OWNER, kind=LocationRole.GUEST, place=BUILDING)
    def test_a_grant_asks_for_the_rung_above_it(
        self, rung: int | None, kind: str, place: str
    ) -> None:
        self.stand(rung)
        before = LocationTenancy.objects.count()
        where = {key: row for key, row in self.at(place).items() if key != "parent_type"}
        allowed = rung is not None and rung >= self.NEEDS[kind]
        self.assertEqual(can_grant(self.persona(YSMAY), self.room(CHAMBER), kind), allowed)

        asked = {"kind": kind, "tenant_persona": self.persona("stranger"), **where}
        # A person gives a grant in a room; one over a whole area is the system's to give.
        if allowed and place == CHAMBER:
            row = grant_tenancy(granted_by=self.persona(YSMAY), **asked)
            self.assertEqual((row.kind, row.granted_by), (kind, self.persona(YSMAY)))
        else:
            with self.assertRaises(TenancyGrantNotPermitted):
                grant_tenancy(granted_by=self.persona(YSMAY), **asked)
            self.assertEqual(LocationTenancy.objects.count(), before)
        self.assertIsNone(grant_tenancy(**asked).granted_by)

    @settings(max_examples=40, deadline=None)
    @given(
        rung=st.sampled_from([None, 0, 1, 2, OWNER]),
        kind=st.sampled_from(LADDER),
        given_by=st.sampled_from([YSMAY, "stranger", None]),
        held_by=st.sampled_from([YSMAY, "member"]),
    )
    # A trustee cannot put out a tenant the owner let in, nor a lapsed tenant take a key back.
    @example(rung=2, kind=LocationRole.TENANT, given_by="stranger", held_by="member")
    @example(rung=None, kind=LocationRole.GUEST, given_by=YSMAY, held_by="member")
    @example(rung=0, kind=LocationRole.GUEST, given_by=YSMAY, held_by="member")
    # What the system gave ends for its holder and for the owner.
    @example(rung=2, kind=LocationRole.GUEST, given_by=None, held_by="member")
    @example(rung=OWNER, kind=LocationRole.TRUSTEE, given_by=None, held_by="member")
    def test_a_grant_ends_for_its_holder_the_owner_or_the_one_who_gave_it(
        self, rung: int | None, kind: str, given_by: str | None, held_by: str
    ) -> None:
        self.stand(rung)
        grant = self.grant(
            CHAMBER,
            YSMAY if held_by == YSMAY else HOUSE,
            kind=kind,
            granted_by=self.persona(given_by) if given_by else None,
        )
        # The holder's own row may be the rung she stands on, so she is asked last.
        gave_it = given_by == YSMAY
        still_may = rung is not None and rung >= self.NEEDS[kind]
        if held_by == YSMAY or rung == OWNER or (gave_it and still_may):
            asked = timezone.now()
            end_room_tenancy(persona=self.persona(YSMAY), tenancy=grant)
            self.assertLessEqual(asked, grant.ends_at)
            self.assertLessEqual(grant.ends_at, timezone.now())
            return
        with self.assertRaises(RoomEditError) as refused:
            end_room_tenancy(persona=self.persona(YSMAY), tenancy=grant)
        self.assertEqual(
            refused.exception.user_message,
            "You no longer have the standing here to take that back."
            if gave_it
            else "You didn't grant that, so you can't take it back. Only the owner can.",
        )
        self.assertIsNone(LocationTenancy.objects.get(pk=grant.pk).ends_at)


class ShelterAddsUp(PlacesCase):
    """``hazard_is_covered_for``: "room cascade value + position shelter value >= threshold", so
    "the tent's shelter adds to the room's value regardless of room overrides" (#1756)."""

    @classmethod
    def make_more(cls) -> None:
        cls.radiant_pk = DamageTypeFactory().pk
        room = ObjectDB.objects.get(pk=cls.room_pks[CHAMBER])
        blueprint = create_blueprint("Tavern")
        add_blueprint_position(blueprint, "Under the Table")
        cls.position_pk = instantiate_blueprint(blueprint, room)[0].pk
        cls.character_pk = CharacterFactory(location=room).pk

    @settings(max_examples=25, deadline=None)
    @given(
        room_value=st.integers(-5, 60),
        fixed=st.booleans(),
        tent=st.integers(0, 60),
        inside=st.booleans(),
        threshold=st.integers(1, 120),
    )
    # A tent covers in a room set to give none, and nobody who stands outside it.
    @example(room_value=0, fixed=True, tent=1, inside=True, threshold=1)
    @example(room_value=0, fixed=True, tent=1, inside=False, threshold=1)
    @example(room_value=50, fixed=False, tent=60, inside=True, threshold=110)
    @example(room_value=50, fixed=False, tent=60, inside=True, threshold=111)
    def test_the_room_and_the_place_in_it_are_counted_together(
        self, room_value: int, fixed: bool, tent: int, inside: bool, threshold: int
    ) -> None:
        radiant = DamageType.objects.get(pk=self.radiant_pk)
        position = Position.objects.get(pk=self.position_pk)
        character = ObjectDB.objects.get(pk=self.character_pk)
        model = LocationValueOverride if fixed else LocationValueModifier
        model.objects.create(
            **self.at(CHAMBER), key_type=KeyType.DAMAGE_TYPE, damage_type=radiant, value=room_value
        )
        PositionShelter.objects.create(position=position, damage_type=radiant, value=tent)
        if inside:
            place_in_position(character, position)

        room = self.room(CHAMBER)
        total = room_value + (tent if inside else 0)
        self.assertEqual(
            hazard_is_covered_for(character, room, radiant, threshold=threshold),
            total >= threshold,
        )
        # Asked for no amount, any shelter at all covers.
        self.assertEqual(hazard_is_covered_for(character, room, radiant), total > 0)
        self.assertFalse(hazard_is_covered_for(character, None, radiant))


class EachSourceKeepsItsOwnRow(PlacesCase):
    """A room's aura from one source is "one cascade row" that each deed adds to
    (``upsert_room_resonance_modifier``), and it does not fade. A stat from one source is set,
    "not added", and setting it to 0 "deletes the row" (``set_room_stat_modifier``)."""

    @classmethod
    def make_more(cls) -> None:
        cls.resonance_pk = ResonanceFactory().pk

    @settings(max_examples=25, deadline=None)
    @given(
        writes=st.lists(
            st.tuples(st.sampled_from(["defiled", "blessed"]), st.integers(-40, 40)), max_size=6
        )
    )
    @example(writes=[("defiled", 10), ("defiled", 15), ("blessed", -5), ("defiled", 0)])
    def test_an_aura_adds_up_and_a_stat_is_set(self, writes: list[tuple[str, int]]) -> None:
        profile = self.room(CHAMBER).room_profile
        resonance = Resonance.objects.get(pk=self.resonance_pk)
        added: dict[str, int] = {}
        last: dict[str, int] = {}
        for source, amount in writes:
            upsert_room_resonance_modifier(profile, resonance, source=source, delta=amount)
            set_room_stat_modifier(profile, StatKey.HEAT, source=source, value=amount)
            added[source] = added.get(source, 0) + amount
            last[source] = amount
        rows = LocationValueModifier.objects.filter(room_profile=profile)
        self.assertCountEqual(
            rows.filter(resonance=resonance).values_list("source", "value", "change_per_day"),
            [(source, total, 0) for source, total in added.items()],
        )
        self.assertCountEqual(
            rows.filter(stat_key=StatKey.HEAT).values_list("source", "value"),
            [(source, amount) for source, amount in last.items() if amount],
        )


class ARoomShowsItsOwnPictureOrTheNearestArea(PlacesCase):
    @classmethod
    def make_more(cls) -> None:
        cls.picture_pks = {place: MediaFactory(player_data=None).pk for place in PLACES}

    @settings(max_examples=25, deadline=None)
    @given(pictured=st.sets(places))
    @example(pictured={CHAMBER, BUILDING})
    @example(pictured={WARD, BARONY, ELSEWHERE})
    @example(pictured=set())
    def test_the_nearest_picture_is_shown(self, pictured: set[str]) -> None:
        url = {
            place: Media.objects.get(pk=self.picture_pks[place]).cloudinary_url
            for place in pictured
        }
        for place in pictured:
            picture = Media.objects.get(pk=self.picture_pks[place])
            if place in self.room_pks:
                ObjectDisplayData.objects.create(object=self.room(place), thumbnail=picture)
                continue
            area = Area.objects.get(pk=self.area_pks[place])
            area.art = picture
            area.save(update_fields=["art"])

        self.assertIsNone(resolve_area_art(None))
        for name in ("yard", CHAMBER, SHED):
            shown = next((url[place] for place in STANDS_IN[name] if place in url), None)
            profile = RoomProfile.objects.get(pk=self.room_pks[name])
            self.assertEqual(resolve_area_art(profile), shown, name)
            # A caller that already read the room's own picture is answered the same.
            own = url.get(name)
            self.assertEqual(resolve_area_art(profile, thumbnail_url=own), shown, name)
            read = "https://example.test/already-read.png"
            self.assertEqual(resolve_area_art(profile, thumbnail_url=read), read, name)


class ARowNamesExactlyOnePlaceHolderAndKey(SimpleTestCase):
    """``DiscriminatorMixin``: a row's type names one column, and it "verifies that exactly one
    matching target is set". The writers and readers ask the same of what they are passed."""

    def test_a_row_is_refused_unless_only_the_named_columns_are_filled(self) -> None:
        """Every type with every set of filled columns, since there are few enough to try."""
        for model, holder in (
            (LocationValueOverride, None),
            (LocationValueModifier, None),
            (LocationOwnership, "holder"),
            (LocationTenancy, "tenant"),
        ):
            for place, second in product(
                LocationParentType.values, [*KeyType.values, *HolderType.values]
            ):
                self.try_every_filling(model, holder, place, second)

    def try_every_filling(self, model: type, holder: str | None, place: str, second: str) -> None:
        places = {"area": Area(), "room_profile": RoomProfile()}
        if holder:
            seconds = {f"{holder}_persona": Persona(), f"{holder}_organization": Organization()}
            types, named = HolderType.values, f"{holder}_{second}"
            row_type, others = f"{holder}_type", {}
        else:
            seconds = {
                "stat_key": StatKey.CRIME,
                "resonance": Resonance(),
                "damage_type": DamageType(),
            }
            types, named = KeyType.values, "stat_key" if second == KeyType.STAT else second
            row_type, others = "key_type", {"value": 1}
        place_named = {"area": "area", "room": "room_profile"}[place]
        links = [column.name for column in model._meta.fields if column.is_relation]
        for size in range(len(places) + len(seconds) + 1):
            for filled in combinations([*places, *seconds], size):
                row = model(
                    parent_type=place,
                    **{row_type: second},
                    **{name: (places | seconds)[name] for name in filled},
                    **others,
                )
                wrong = (set(filled) & set(places)) ^ {place_named}
                # A type of the other kind of row names no column at all.
                wrong |= (set(filled) & set(seconds)) ^ {named} if second in types else {row_type}
                if not wrong:
                    row.clean()
                    # The admin form asks this too. It finds nothing missing in the empty columns.
                    row.clean_fields(exclude=links)
                    continue
                with self.assertRaises(ValidationError) as refused:
                    row.clean()
                self.assertEqual(set(refused.exception.message_dict), wrong, (model, place, second))

    @given(
        area=st.booleans(), room=st.booleans(), persona=st.booleans(), organization=st.booleans()
    )
    def test_a_deed_or_grant_is_asked_for_one_place_and_one_holder(
        self, area: bool, room: bool, persona: bool, organization: bool
    ) -> None:
        assume(area == room or persona == organization)
        where = {"area": Area() if area else None, "room_profile": RoomProfile() if room else None}
        who = (Persona() if persona else None, Organization() if organization else None)
        with self.assertRaises(ValueError):
            transfer_ownership(**where, to_persona=who[0], to_organization=who[1])
        with self.assertRaises(ValueError):
            grant_tenancy(
                kind=LocationRole.GUEST, **where, tenant_persona=who[0], tenant_organization=who[1]
            )
        if area == room:
            with self.assertRaisesRegex(ValueError, "exactly one"):
                ownership_history_for(**where)
            with self.assertRaisesRegex(ValueError, "exactly one"):
                tenancy_history_for(**where)

    @given(asked=st.sets(st.sampled_from(["stat_key", "resonance", "damage_type"])))
    def test_a_reading_is_asked_for_one_key(self, asked: set[str]) -> None:
        assume(len(asked) != 1)
        sample = {"stat_key": StatKey.CRIME, "resonance": Resonance(), "damage_type": DamageType()}
        with self.assertRaises(ValueError):
            effective_value(ObjectDB(), **{key: sample[key] for key in asked})
        # The reader for many rooms takes a stat or a resonance: neither, and both.
        if "damage_type" not in asked:
            with self.assertRaises(ValueError):
                effective_values_for_rooms(
                    [],
                    stat_keys=[StatKey.CRIME] if asked else None,
                    resonances=[Resonance()] if asked else None,
                )
