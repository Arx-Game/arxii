"""Fuzz: who counts as away, who is released, and who counts as a player's character.

The rules, from the docstrings of ``world.roster.services.activity``
and ``CharacterSheet`` (#671, #2728, #3996, ADR-0317, ADR-4418):

    Away: "Recently inactive (14+ days)", "Short inactive (30+ days)", "Long inactive
        (90+ days)", "Dormant (365+ days)", counted from the newest signal. A LOW
        character reads the account login only; HIGH also reads the last time the
        character entered the world.
    The weekly sweep: "every character goes INACTIVE at 30 days"; "demotion only"; NPCs are
        "excluded by shelf"; "FROZEN is never touched by cron"; a hiatus "is only ended here
        when it has expired", and the same run never also demotes. A roster character with
        a HIGH or LOW requirement is handed back; "a player's own character is theirs".
    A hiatus ends in the future and lasts a year at most. Only a living, active original
        character freezes, and it cannot thaw for 30 days.
    "A story NPC is never a player character, even while a GM or Guide plays it", and a GM's
        own character on the NPC shelf is not a story NPC. Otherwise a character is a
        player's when an account holds it or somebody is puppeting it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import product

from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import ActivityState, DecayTier, LifecycleState
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.models import RosterEntry, RosterTenure
from world.roster.models.choices import ActivityRequirement, CreationProvenance, RosterType
from world.roster.seeds import ensure_rosters
from world.roster.services.activity import (
    FreezeError,
    HiatusError,
    LifecycleStateError,
    declare_hiatus,
    end_hiatus,
    freeze_character,
    is_original_character,
    is_player_character,
    is_story_npc,
    mark_character_active,
    set_lifecycle_state,
    story_npc_sheet_ids,
    sweep_activity_states,
    unfreeze_character,
)

GM_TYPECLASS = "typeclasses.gm_characters.GMCharacter"

#: The four labels as the issue writes them, longest absence first.
TIERS = (
    (365, DecayTier.DORMANT),
    (90, DecayTier.LONG_INACTIVE),
    (30, DecayTier.SHORT_INACTIVE),
    (14, DecayTier.RECENT_INACTIVE),
)

days = st.one_of(st.integers(0, 500), st.sampled_from([13, 14, 29, 30, 89, 90, 364, 365]))
requirements = st.sampled_from(ActivityRequirement.values)
provenances = st.sampled_from(CreationProvenance.values)
activity_states = st.sampled_from(ActivityState.values)
lifecycle_states = st.sampled_from(LifecycleState.values)


def held_character(  # noqa: PLR0913 - one keyword per thing the rules read
    *,
    shelf: str = RosterType.ACTIVE,
    requirement: str = ActivityRequirement.HIGH,
    provenance: str = CreationProvenance.STAFF,
    login_days: int = 0,
    entered_days: int | None = None,
    state: str = ActivityState.ACTIVE,
    until: datetime | None = None,
    lifecycle: str = LifecycleState.ALIVE,
) -> tuple[CharacterSheet, RosterEntry, RosterTenure]:
    """A character on ``shelf`` with a player, whose signals are that many days old."""
    flush_cache()  # an earlier example's rows were rolled back; forget them
    now = timezone.now()
    sheet = CharacterSheetFactory(
        activity_state=state, activity_state_until=until, lifecycle_state=lifecycle
    )
    entry = RosterEntryFactory(
        character_sheet=sheet,
        roster=ensure_rosters()[shelf],
        activity_requirement=requirement,
        creation_provenance=provenance,
        last_puppeted=None if entered_days is None else now - timedelta(days=entered_days),
    )
    tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
    account = tenure.player_data.account
    account.last_login = now - timedelta(days=login_days)
    account.save(update_fields=["last_login"])
    return sheet, entry, tenure


def days_away(requirement: str, login_days: int, entered_days: int | None) -> int:
    if requirement == ActivityRequirement.LOW or entered_days is None:
        return login_days
    return min(login_days, entered_days)


class HowLongSomebodyHasBeenAway(HypothesisTestCase):
    @settings(max_examples=30)
    @given(requirement=requirements, login=days, entered=st.none() | days)
    @example(requirement=ActivityRequirement.LOW, login=1, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=13, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=14, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=29, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=30, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=89, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=90, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=364, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=365, entered=None)
    @example(requirement=ActivityRequirement.LOW, login=100, entered=2)
    @example(requirement=ActivityRequirement.HIGH, login=100, entered=2)
    def test_the_tier_is_the_biggest_the_newest_signal_reaches(
        self, requirement: str, login: int, entered: int | None
    ) -> None:
        sheet, _entry, _tenure = held_character(
            requirement=requirement, login_days=login, entered_days=entered
        )
        away = days_away(requirement, login, entered)

        assert sheet.decay_tier == next((tier for least, tier in TIERS if away >= least), None)

    def test_only_a_living_active_character_is_not_dormant(self) -> None:
        for state, lifecycle in product(ActivityState.values, LifecycleState.values):
            with self.subTest(state=state, lifecycle=lifecycle):
                sheet = CharacterSheet(activity_state=state, lifecycle_state=lifecycle)

                awake = (state, lifecycle) == (ActivityState.ACTIVE, LifecycleState.ALIVE)
                assert sheet.is_dormant is not awake


class TheWeeklySweep(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        shelf=st.sampled_from([RosterType.ACTIVE, RosterType.ACTIVE, RosterType.NPC]),
        requirement=requirements,
        provenance=provenances,
        login=days,
        state=activity_states,
        until_days=st.integers(-40, 40).filter(bool),
    )
    @example(  # handed back
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.HIGH,
        provenance=CreationProvenance.STAFF,
        login=60,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # LOW is handed back too, on the thirtieth day
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.LOW,
        provenance=CreationProvenance.STAFF,
        login=30,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # a day short
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.LOW,
        provenance=CreationProvenance.STAFF,
        login=29,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # seen this week
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.HIGH,
        provenance=CreationProvenance.STAFF,
        login=3,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # flagged, and kept: nothing was expected
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.NONE,
        provenance=CreationProvenance.STAFF,
        login=400,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # flagged, and kept: a player's own
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.HIGH,
        provenance=CreationProvenance.PLAYER,
        login=400,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # never examined
        shelf=RosterType.NPC,
        requirement=ActivityRequirement.HIGH,
        provenance=CreationProvenance.STAFF,
        login=400,
        state=ActivityState.ACTIVE,
        until_days=1,
    )
    @example(  # back from a hiatus, with the grace of one sweep
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.LOW,
        provenance=CreationProvenance.STAFF,
        login=60,
        state=ActivityState.HIATUS,
        until_days=-1,
    )
    @example(  # still on hiatus
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.HIGH,
        provenance=CreationProvenance.STAFF,
        login=60,
        state=ActivityState.HIATUS,
        until_days=30,
    )
    @example(  # frozen, with its thirty days still running
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.LOW,
        provenance=CreationProvenance.STAFF,
        login=400,
        state=ActivityState.FROZEN,
        until_days=20,
    )
    @example(  # frozen, and free to thaw: still not the sweep's to end
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.LOW,
        provenance=CreationProvenance.STAFF,
        login=400,
        state=ActivityState.FROZEN,
        until_days=-1,
    )
    @example(  # a returning player is not promoted here
        shelf=RosterType.ACTIVE,
        requirement=ActivityRequirement.LOW,
        provenance=CreationProvenance.STAFF,
        login=5,
        state=ActivityState.INACTIVE,
        until_days=1,
    )
    def test_who_is_flagged_and_who_is_handed_back(  # noqa: PLR0913 - one draw per rule input
        self,
        shelf: str,
        requirement: str,
        provenance: str,
        login: int,
        state: str,
        until_days: int,
    ) -> None:
        until = None
        if state in {ActivityState.HIATUS, ActivityState.FROZEN}:
            until = timezone.now() + timedelta(days=until_days)
        sheet, entry, tenure = held_character(
            shelf=shelf,
            requirement=requirement,
            provenance=provenance,
            login_days=login,
            state=state,
            until=until,
        )
        swept = shelf == RosterType.ACTIVE
        flagged = swept and state == ActivityState.ACTIVE and login >= 30
        released = (
            flagged
            and provenance != CreationProvenance.PLAYER
            and requirement in {ActivityRequirement.HIGH, ActivityRequirement.LOW}
        )
        back = swept and state == ActivityState.HIATUS and until_days < 0

        report = sweep_activity_states()

        for row in (sheet, entry, tenure):
            row.refresh_from_db()
        assert report == {
            "flipped_to_inactive": int(flagged),
            "released": int(released),
            "hiatus_expired": int(back),
        }
        if flagged:
            assert sheet.activity_state == ActivityState.INACTIVE
        elif back:
            assert (sheet.activity_state, sheet.activity_state_until) == (
                ActivityState.ACTIVE,
                None,
            )
        else:
            assert (sheet.activity_state, sheet.activity_state_until) == (state, until)
        assert (tenure.end_date is not None) is released
        assert entry.roster.roster_type == (RosterType.AVAILABLE if released else shelf)

    def test_coming_back_wakes_only_a_character_the_sweep_put_down(self) -> None:
        """HIATUS and FROZEN are the player's own choice, so entering the world ends neither."""
        after = {
            ActivityState.INACTIVE: (True, ActivityState.ACTIVE),
            ActivityState.ACTIVE: (False, ActivityState.ACTIVE),
            ActivityState.HIATUS: (False, ActivityState.HIATUS),
            ActivityState.FROZEN: (False, ActivityState.FROZEN),
        }
        assert set(after) == set(ActivityState)
        for state, (woken, now_is) in after.items():
            with self.subTest(state=state):
                sheet, _entry, _tenure = held_character(state=state)

                assert mark_character_active(sheet) is woken

                sheet.refresh_from_db()
                assert sheet.activity_state == now_is


class SettingACharacterAside(HypothesisTestCase):
    @settings(max_examples=30)
    @given(minutes=st.integers(-800 * 24 * 60, 800 * 24 * 60))
    @example(minutes=-24 * 60)
    @example(minutes=0)
    @example(minutes=1)
    @example(minutes=14 * 24 * 60)
    @example(minutes=365 * 24 * 60)
    @example(minutes=365 * 24 * 60 + 1)
    @example(minutes=366 * 24 * 60)
    def test_a_hiatus_ends_in_the_future_and_within_a_year(self, minutes: int) -> None:
        sheet, _entry, _tenure = held_character()
        with self.assertRaises(HiatusError):
            end_hiatus(sheet)
        end = timezone.now() + timedelta(minutes=minutes)

        if not 0 < minutes <= 365 * 24 * 60:
            with self.assertRaises(HiatusError):
                declare_hiatus(sheet, end)
            sheet.refresh_from_db()
            assert sheet.activity_state == ActivityState.ACTIVE
            return
        declare_hiatus(sheet, end)
        sheet.refresh_from_db()
        assert (sheet.activity_state, sheet.activity_state_until) == (ActivityState.HIATUS, end)
        end_hiatus(sheet)
        sheet.refresh_from_db()
        assert (sheet.activity_state, sheet.activity_state_until) == (ActivityState.ACTIVE, None)

    @settings(max_examples=30)
    @given(provenance=provenances, state=activity_states, lifecycle=lifecycle_states)
    @example(
        provenance=CreationProvenance.STAFF,
        state=ActivityState.ACTIVE,
        lifecycle=LifecycleState.ALIVE,
    )
    @example(
        provenance=CreationProvenance.PLAYER,
        state=ActivityState.HIATUS,
        lifecycle=LifecycleState.ALIVE,
    )
    @example(
        provenance=CreationProvenance.PLAYER,
        state=ActivityState.ACTIVE,
        lifecycle=LifecycleState.DEAD,
    )
    @example(
        provenance=CreationProvenance.PLAYER,
        state=ActivityState.ACTIVE,
        lifecycle=LifecycleState.ALIVE,
    )
    def test_who_freezes_and_when_they_thaw(
        self, provenance: str, state: str, lifecycle: str
    ) -> None:
        sheet, _entry, _tenure = held_character(
            provenance=provenance, state=state, lifecycle=lifecycle
        )
        assert is_original_character(sheet) is (provenance == CreationProvenance.PLAYER)
        may_freeze = (provenance, state, lifecycle) == (
            CreationProvenance.PLAYER,
            ActivityState.ACTIVE,
            LifecycleState.ALIVE,
        )
        if not may_freeze:
            with self.assertRaises(FreezeError):
                freeze_character(sheet)
            sheet.refresh_from_db()
            assert sheet.activity_state == state
            return
        before = timezone.now()
        freeze_character(sheet)
        sheet.refresh_from_db()
        assert sheet.activity_state == ActivityState.FROZEN
        thaws = sheet.activity_state_until - timedelta(days=30)
        assert before <= thaws <= timezone.now()
        with self.assertRaises(FreezeError):
            unfreeze_character(sheet)
        sheet.activity_state_until = timezone.now() - timedelta(seconds=1)
        sheet.save(update_fields=["activity_state_until"])
        unfreeze_character(sheet)
        sheet.refresh_from_db()
        assert sheet.activity_state == ActivityState.ACTIVE

    @settings(max_examples=30)
    @given(state=lifecycle_states | st.text(max_size=12))
    @example(state=LifecycleState.DEAD)
    @example(state="BANANA")
    def test_a_life_can_only_be_set_to_a_state_there_is(self, state: str) -> None:
        sheet, _entry, _tenure = held_character()

        if state not in LifecycleState.values:
            with self.assertRaises(LifecycleStateError):
                set_lifecycle_state(sheet, state)
            sheet.refresh_from_db()
            assert sheet.lifecycle_state == LifecycleState.ALIVE
            return
        set_lifecycle_state(sheet, state)
        sheet.refresh_from_db()
        assert sheet.lifecycle_state == state
        assert sheet.lifecycle_state_at is not None


class WhoseCharacterThisIs(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        cast=st.lists(
            st.tuples(
                st.none() | st.sampled_from(RosterType.values),  # the shelf, or no entry
                st.booleans(),  # a GM's own character
                st.booleans(),  # an account holds it
                st.booleans(),  # somebody is puppeting it
            ),
            min_size=1,
            max_size=3,
        )
    )
    @example(cast=[(RosterType.NPC, False, True, True), (RosterType.NPC, True, True, False)])
    @example(cast=[(RosterType.ACTIVE, False, True, False), (None, False, False, True)])
    @example(cast=[(RosterType.AVAILABLE, False, False, False)])
    @example(cast=[(RosterType.NPC, False, True, False)])
    @example(
        cast=[
            (RosterType.NPC, False, True, True),
            (RosterType.ACTIVE, False, True, False),
            (RosterType.NPC, True, True, False),
        ]
    )
    def test_npcs_and_player_characters(
        self, cast: list[tuple[str | None, bool, bool, bool]]
    ) -> None:
        flush_cache()
        shelves = ensure_rosters()
        npcs: set[int] = set()
        sheets = []
        for shelf, gms_own, held, puppeted in cast:
            character = CharacterFactory()
            if gms_own:
                character.db_typeclass_path = GM_TYPECLASS
            if puppeted:
                character.db_account = AccountFactory()
            character.save()
            sheet = CharacterSheetFactory(character=character)
            if shelf is not None:
                entry = RosterEntryFactory(character_sheet=sheet, roster=shelves[shelf])
                if held:
                    RosterTenureFactory(roster_entry=entry, end_date=None)
            npc = shelf == RosterType.NPC and not gms_own
            if npc:
                npcs.add(sheet.pk)
            sheets.append(sheet)
            played = puppeted or (held and shelf is not None)

            assert is_story_npc(sheet) is npc
            assert is_player_character(sheet) is (played and not npc)
        assert story_npc_sheet_ids(sheet.pk for sheet in sheets) == npcs
