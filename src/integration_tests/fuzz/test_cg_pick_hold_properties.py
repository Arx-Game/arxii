"""Fuzz: a held place is never offered to another application, and a pool never overfills (#6162).

The two statements come from the issue's "Test seams" section, which rests on rulings 1 and 4:

- "It checks that no place is offered to an application while another live application
  holds it."
- "It also checks that a pool is never held by more live applications than it has
  openings."

Ruling 1: "clicking something should probably reserve the slot while the app is in progress
unless a week of inactivity on the app has gone by (or they are staff)". Ruling 4: "A held
pick is absent for other players", "A new pick ... frees the old pick at once", "The week
does not run while staff have the application", "A denied or withdrawn application frees the
pick". Ruling 5: "every barony that hasn't been directly apped already be held by the family
that takes the county". Call 9: of two live applications sharing a pick, the older keeps it.

The scenario is the journeys' (``PickHoldScenarioCase``): Brask's two named slots and pool of
one, Vell's named slot, Orme's pool of two, a counted opening at Ashe, and a county with two
baronies, with three applications (Amy's, Ben's, a staff account's) in that order of age.
Hypothesis draws a run of steps over the three: a pick through the draft API, eight idle
days, a return (opening the application), and a change of application status. After every
step both statements are checked through the reads a player uses.

Which applications are live comes from ``holds.live_drafts()``; what each one holds against
another is worked out here from the rulings' words, never by asking ``holds.held_by_others``.
Each example runs in its own transaction and the identity map is emptied before it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db.models import Q
from evennia.utils.idmapper.models import flush_cache
from hypothesis import HealthCheck, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from integration_tests.test_cg_pick_hold_journeys import (
    OPENING_FILLED,
    POSITION_CLAIMED,
    PickHoldScenarioCase,
)
from world.character_creation import holds
from world.character_creation.constants import ApplicationStatus
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.validators import get_lineage_errors

WHO = ("amy", "ben", "staff")
PICKS = (
    "slot Maren",
    "slot Kael",
    "slot Vesna",
    "pool of one",
    "pool of two",
    "counted opening",
    "county",
    "first barony",
    "second barony",
)
STATUSES = (
    ApplicationStatus.SUBMITTED,
    ApplicationStatus.REVISIONS_REQUESTED,
    ApplicationStatus.DENIED,
    ApplicationStatus.WITHDRAWN,
)
_ENDED = (ApplicationStatus.DENIED, ApplicationStatus.WITHDRAWN)
_WITH_STAFF = (ApplicationStatus.SUBMITTED, ApplicationStatus.IN_REVIEW)
#: A pick, an idle week or a return, and a status change are drawn equally often, so runs
#: reach a player coming back to a taken place, and a lost place sent to staff.
ACTIONS = st.one_of(
    st.sampled_from(PICKS), st.sampled_from(("idle", "open")), st.sampled_from(STATUSES)
)
steps = st.lists(st.tuples(st.sampled_from(WHO), ACTIONS), min_size=1, max_size=8)
#: Amy's place is taken while she is idle, then staff get her application: two live
#: applications now share a place, and the older keeps it.
TAKEN_THEN_SUBMITTED = [
    ("amy", "pool of one"),
    ("amy", "idle"),
    ("ben", "pool of one"),
    ("amy", "open"),
    ("amy", ApplicationStatus.SUBMITTED),
    ("staff", "pool of one"),
]


@dataclass(frozen=True)
class _Row:
    """One application's picks and its age, read straight from its columns."""

    pk: int
    age: tuple[Any, int]
    slot: int | None
    pool: int | None
    vacancy: int | None
    title: int | None


@dataclass(frozen=True)
class _Against:
    """What the other live applications hold against one viewer, by the rulings' words."""

    slots: frozenset[int]
    rooms: dict[tuple[str, int], int]
    lands: frozenset[int]


class NoHeldPlaceIsOffered(HypothesisTestCase, PickHoldScenarioCase):
    def setup_example(self) -> None:
        super().setup_example()
        flush_cache()  # the last example's rows are rolled back; forget them

    # -- the places, by name ------------------------------------------------------

    def body(self, pick: str) -> tuple[str, int, dict[str, Any]]:
        """The column a pick changes, its value, and the body the wizard sends.

        A place in a family is picked on that family's card, and a land in the house
        builder, which the page shows only with no family joined.
        """
        if pick.startswith("slot "):
            name = pick.removeprefix("slot ")
            pk = self.slot_pks[name]
            family = self.family_pks["Vell" if name == "Vesna" else "Brask"]
            return (
                "claimed_kin_slot_id",
                pk,
                {"family_id": family, "claimed_kin_slot_id": pk, "claimed_kin_pool_id": None},
            )
        if pick.startswith("pool "):
            pk = self.pool_pk if pick == "pool of one" else self.wide_pool_pk
            family = self.family_pks["Brask" if pick == "pool of one" else "Orme"]
            return (
                "claimed_kin_pool_id",
                pk,
                {"family_id": family, "claimed_kin_pool_id": pk, "claimed_kin_slot_id": None},
            )
        if pick == "counted opening":
            return "selected_vacancy_id", self.vacancy_pk, {"selected_vacancy_id": self.vacancy_pk}
        pk = {
            "county": self.county_pk,
            "first barony": self.barony_pks[0],
            "second barony": self.barony_pks[1],
        }[pick]
        return "claimed_title_id", pk, {"family_id": None, "claimed_title_id": pk}

    def capacities(self) -> dict[tuple[str, int], int]:
        """Every place held one application at a time, with its number of openings."""
        return {
            ("pool", self.pool_pk): 1,
            ("pool", self.wide_pool_pk): 2,
            ("vacancy", self.vacancy_pk): 1,
        }

    # -- the model of the rule ---------------------------------------------------

    def snapshot(self) -> tuple[dict[int, _Row], set[int]]:
        """Every application's picks, and which of them are live today."""
        pks = list(self.draft_pks.values())
        rows = {
            # A land counts only while no family is joined: "a player who joins another
            # family ... has left the house" (``CharacterDraft.house_claim_in_use``, #5773).
            pk: _Row(pk, (created, pk), slot, pool, vacancy, title if family is None else None)
            for pk, created, slot, pool, vacancy, title, family in CharacterDraft.objects.filter(
                pk__in=pks
            ).values_list(
                "pk",
                "created_at",
                "claimed_kin_slot_id",
                "claimed_kin_pool_id",
                "selected_vacancy_id",
                "claimed_title_id",
                "family_id",
            )
        }
        live = set(holds.live_drafts().filter(pk__in=pks).values_list("pk", flat=True))
        return rows, live

    @staticmethod
    def place_of(row: _Row, kind: str) -> int | None:
        return row.pool if kind == "pool" else row.vacancy

    def against(self, viewer_pk: int, rows: dict[int, _Row], live: set[int]) -> _Against:
        """What live applications other than ``viewer_pk`` hold against it.

        A slot or land another live application picked is held, unless the viewer is live,
        picked it too, and is the older (call 9). A pool or counted opening keeps its places
        for the oldest live applications that picked it, one each; the viewer reads the
        openings that none of the others keeping a place has. A county held by another live
        application also holds each barony no live application picked by itself (ruling 5).
        """
        viewer = rows[viewer_pk]
        viewer_live = viewer_pk in live
        others = [rows[pk] for pk in live if pk != viewer_pk]

        def kept_by_viewer(mine: int | None, theirs: _Row) -> bool:
            return viewer_live and mine is not None and viewer.age < theirs.age

        slots = frozenset(
            other.slot
            for other in others
            if other.slot is not None
            and not (kept_by_viewer(viewer.slot, other) and viewer.slot == other.slot)
        )
        direct = {
            other.title
            for other in others
            if other.title is not None
            and not (kept_by_viewer(viewer.title, other) and viewer.title == other.title)
        }
        lands = set(direct)
        if self.county_pk in direct:
            picked_by_live = {rows[pk].title for pk in live}
            lands |= {pk for pk in self.barony_pks if pk not in picked_by_live}
        rooms = {}
        for (kind, place), openings in self.capacities().items():
            holders = sorted(
                (rows[pk] for pk in live if self.place_of(rows[pk], kind) == place),
                key=lambda row: row.age,
            )
            keepers = [row.pk for row in holders[:openings]]
            rooms[kind, place] = openings - len([pk for pk in keepers if pk != viewer_pk])
        return _Against(slots=slots, rooms=rooms, lands=frozenset(lands))

    # -- the steps ----------------------------------------------------------------

    def set_status(self, who: str, status: str) -> None:
        """Staff move the application; a draft has one application row, so it is updated."""
        application = DraftApplication.objects.filter(draft_id=self.draft_pks[who]).first()
        if application is None:
            self.application(who, status)
        elif application.status not in _ENDED:
            application.status = status
            application.save(update_fields=["status"])
        flush_cache()

    def try_pick(self, who: str, pick: str, history: list[tuple[str, str]]) -> None:
        """``who`` saves ``pick``; an accepted new pick was not held against them."""
        field, pk, body = self.body(pick)
        rows, live = self.snapshot()
        draft_pk = self.draft_pks[who]
        mine = rows[draft_pk]
        before = {
            "claimed_kin_slot_id": mine.slot,
            "claimed_kin_pool_id": mine.pool,
            "selected_vacancy_id": mine.vacancy,
            "claimed_title_id": mine.title,
        }[field]
        against = self.against(draft_pk, rows, live)
        response = self.patch(who, body)
        if response.status_code == 403:
            # The draft API refuses every save while staff have the application.
            status = (
                DraftApplication.objects.filter(draft_id=draft_pk)
                .values_list("status", flat=True)
                .first()
            )
            self.assertIn(status, _WITH_STAFF, f"{history}: {response.content!r}")
            return
        self.assertIn(response.status_code, (200, 400), f"{history}: {response.content!r}")
        if response.status_code != 200 or before == pk:
            return
        message = f"{history}: {who} was let pick {pick}, held against them"
        if field == "claimed_kin_slot_id":
            self.assertNotIn(pk, against.slots, message)
        elif field == "claimed_kin_pool_id":
            self.assertGreater(against.rooms["pool", pk], 0, message)
        elif field == "selected_vacancy_id":
            self.assertGreater(against.rooms["vacancy", pk], 0, message)
        else:
            self.assertNotIn(pk, against.lands, message)

    def run_step(self, who: str, action: str, history: list[tuple[str, str]]) -> None:
        if action in PICKS:
            self.try_pick(who, action, history)
        elif action == "idle":
            self.go_idle(who)
        elif action == "open":
            self.open_application(who)
        else:
            self.set_status(who, action)

    # -- the two statements -------------------------------------------------------

    def assert_nothing_held_is_offered(self, history: list[tuple[str, str]]) -> None:
        rows, live = self.snapshot()
        for who in WHO:
            against = self.against(self.draft_pks[who], rows, live)
            message = f"{history}: offered to {who} while held"
            for family in ("Brask", "Vell", "Orme"):
                seats = self.seats(who, family)
                self.assertEqual(seats["slots"] & against.slots, set(), message)
                for pool, count in seats["pools"].items():
                    self.assertLessEqual(count, against.rooms.get(("pool", pool), count), message)
            if self.vacancy_pk in self.openings(who):
                self.assertGreater(against.rooms["vacancy", self.vacancy_pk], 0, message)
            self.assertEqual(self.lands(who) & against.lands, set(), message)

    def assert_no_pool_overfills(self, history: list[tuple[str, str]]) -> None:
        """Live applications that hold a place and are not told they lost it fit in it.

        The Lineage stage is read straight from its validator: opening the application
        through the draft API is itself a return, which would change what is being read.
        """
        rows, live = self.snapshot()
        drafts = {
            draft.pk: draft
            for draft in CharacterDraft.objects.filter(pk__in=live).filter(
                Q(claimed_kin_pool__isnull=False) | Q(selected_vacancy__isnull=False)
            )
        }
        for (kind, place), openings in self.capacities().items():
            line = OPENING_FILLED if kind == "vacancy" else POSITION_CLAIMED
            keeping = [
                pk
                for pk, draft in drafts.items()
                if self.place_of(rows[pk], kind) == place and line not in get_lineage_errors(draft)
            ]
            self.assertLessEqual(
                len(keeping), openings, f"{history}: {kind} {place} held by {keeping}"
            )

    @settings(
        max_examples=30,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    )
    @given(steps)
    @example(TAKEN_THEN_SUBMITTED)
    def test_no_held_place_is_offered_and_no_pool_overfills(
        self, run: list[tuple[str, str]]
    ) -> None:
        history: list[tuple[str, str]] = []
        for who, action in run:
            history.append((who, action))
            self.run_step(who, action, history)
            self.assert_nothing_held_is_offered(history)
            self.assert_no_pool_overfills(history)
