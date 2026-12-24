"""Fuzz: an account's character slots, whatever it holds (#3996, ADR-0317).

The ruling, from the docstring of ``world.roster.services.slots``:

    "An account has ``settings.CHARACTER_SLOTS_BASELINE`` slots plus
    ``PlayerData.extra_character_slots``. A slot is used by a current tenure whose character
    is neither frozen nor retired, by an open ``CharacterDraft`` and by a pending
    ``RosterApplication``. At most one used slot may be a roster character with an activity
    requirement. Staff accounts are exempt."

``exclude_application`` "leaves one pending application out of the count, for the reviewer's
approval re-check".
"""

from __future__ import annotations

from django.test import override_settings
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
import pytest

from evennia_extensions.models import PlayerData
from world.character_creation.factories import CharacterDraftFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.types import ActivityState, LifecycleState
from world.roster.factories import (
    PlayerDataFactory,
    RosterApplicationFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)
from world.roster.models import RosterApplication
from world.roster.models.choices import ActivityRequirement, ApplicationStatus, SlotHolderKind
from world.roster.services.slots import (
    ACTIVITY_SLOT_FULL,
    SLOTS_FULL,
    SlotsFullError,
    assert_slot_available,
    character_slots,
)

HIGH, LOW, NONE = ActivityRequirement.HIGH, ActivityRequirement.LOW, ActivityRequirement.NONE

requirements = st.sampled_from([HIGH, LOW, NONE])
held = st.tuples(
    requirements,
    st.sampled_from([ActivityState.ACTIVE, ActivityState.FROZEN]),
    st.sampled_from([LifecycleState.ALIVE, LifecycleState.DEAD, LifecycleState.RETIRED]),
)
#: An application: its state, and its character's requirement (None: no roster entry at all).
applied = st.tuples(st.sampled_from(ApplicationStatus.values), st.none() | requirements)

PLAIN = (NONE, ActivityState.ACTIVE, LifecycleState.ALIVE)
FROZEN = (HIGH, ActivityState.FROZEN, LifecycleState.ALIVE)
RETIRED = (HIGH, ActivityState.ACTIVE, LifecycleState.RETIRED)
DEAD = (HIGH, ActivityState.ACTIVE, LifecycleState.DEAD)


class Expected:
    """The ruling applied by hand to each thing the account is given, as it is given."""

    def __init__(self) -> None:
        self.kinds: list[str] = []
        self.names: dict[str, list[str]] = {}
        self.blocking: list[str] = []
        self.off_the_roster: list[str] = []
        self.used = 0
        self.activity = 0

    def add(self, kind: str, name: str = "", *, requirement: str | None = None) -> None:
        self.kinds.append(kind)
        self.names.setdefault(kind, []).append(name)
        if kind != SlotHolderKind.FROZEN and requirement in {HIGH, LOW}:
            self.blocking.append(name)
        if kind != SlotHolderKind.FROZEN:
            self.used += 1
            self.activity += requirement in {HIGH, LOW}


def hold(player: PlayerData, expected: Expected, characters: list[tuple[str, str, str]]) -> None:
    for requirement, state, lifecycle in characters:
        sheet = CharacterSheetFactory(activity_state=state, lifecycle_state=lifecycle)
        entry = RosterEntryFactory(character_sheet=sheet, activity_requirement=requirement)
        RosterTenureFactory(roster_entry=entry, player_data=player)
        if lifecycle != LifecycleState.RETIRED:
            frozen = state == ActivityState.FROZEN
            kind = SlotHolderKind.FROZEN if frozen else SlotHolderKind.CHARACTER
            expected.add(kind, sheet.character.key, requirement=requirement)


def apply_for(
    player: PlayerData, expected: Expected, applications: list[tuple[str, str | None]]
) -> RosterApplication | None:
    """File each application; returns one that is still pending, if any is."""
    pending = None
    for status, requirement in applications:
        sheet = CharacterSheetFactory()
        if requirement is not None:
            RosterEntryFactory(character_sheet=sheet, activity_requirement=requirement)
        application = RosterApplicationFactory(player_data=player, character=sheet, status=status)
        if status == ApplicationStatus.PENDING:
            pending = application
            expected.add(SlotHolderKind.APPLICATION, sheet.character.key, requirement=requirement)
            if requirement is None:
                expected.off_the_roster.append(sheet.character.key)
    return pending


def check_the_refusal_helps(refusal: SlotsFullError, expected: Expected) -> None:
    """It names what would free a slot, and only what the player has."""
    words = refusal.user_message
    kinds = expected.kinds
    if refusal.code == ACTIVITY_SLOT_FULL:
        assert all(name in words for name in expected.blocking)
        return
    assert ("freeze or give up one of" in words) is (SlotHolderKind.CHARACTER in kinds)
    assert all(name in words for name in expected.names.get(SlotHolderKind.CHARACTER, []))
    assert ("finish or discard your draft" in words) is (SlotHolderKind.DRAFT in kinds)
    assert ("withdraw a pending application" in words) is (SlotHolderKind.APPLICATION in kinds)


@override_settings(CHARACTER_SLOTS_BASELINE=4)
class TheSlotLedger(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        characters=st.lists(held, max_size=4),
        drafts=st.integers(0, 2),
        applications=st.lists(applied, max_size=2),
        extra=st.integers(0, 2),
        staff=st.booleans(),
        wants_activity=st.booleans(),
    )
    @example([], 0, [], 0, False, False)
    @example([], 0, [], 2, False, False)
    @example([PLAIN], 1, [(ApplicationStatus.PENDING, NONE)], 0, False, False)
    @example([FROZEN, RETIRED, DEAD], 0, [], 0, False, False)
    @example([(HIGH, *PLAIN[1:]), (LOW, *PLAIN[1:]), PLAIN], 0, [], 0, False, True)
    @example([PLAIN] * 3, 1, [], 0, False, False)
    @example([PLAIN] * 3, 0, [(ApplicationStatus.PENDING, NONE)], 0, False, False)
    @example([(HIGH, *PLAIN[1:])], 0, [], 0, False, True)
    @example([(HIGH, *PLAIN[1:])], 0, [], 0, False, False)
    @example([], 0, [(ApplicationStatus.PENDING, HIGH)], 0, False, True)
    @example(
        [], 0, [(ApplicationStatus.PENDING, HIGH), (ApplicationStatus.DENIED, HIGH)], 0, False, True
    )
    @example([], 0, [(ApplicationStatus.PENDING, None)], 0, False, True)
    @example([(HIGH, *PLAIN[1:])] * 4, 1, [], 0, True, True)
    @example([FROZEN], 0, [], 0, False, True)
    def test_what_is_counted_and_when_another_is_refused(  # noqa: PLR0913 - one draw per rule
        self, characters, drafts, applications, extra, staff, wants_activity
    ) -> None:
        flush_cache()  # an earlier example's rows were rolled back; forget them
        player = PlayerDataFactory(account__is_staff=staff, extra_character_slots=extra)
        expected = Expected()
        hold(player, expected, characters)
        for _ in range(drafts):
            CharacterDraftFactory(account=player.account)
            expected.add(SlotHolderKind.DRAFT)
        pending = apply_for(player, expected, applications)
        flush_cache()  # read it the way the next request does
        account = AccountDB.objects.get(pk=player.account_id)

        slots = character_slots(account)

        total = 4 + extra
        assert slots.total == (None if staff else total)
        assert (slots.used, slots.activity_used) == (expected.used, expected.activity)
        assert sorted(holder.kind for holder in slots.holders) == sorted(expected.kinds)
        # A frozen character is listed, and takes no slot; everything else listed takes one.
        spared = [holder.kind for holder in slots.holders if not holder.counts]
        assert spared == [SlotHolderKind.FROZEN] * expected.kinds.count(SlotHolderKind.FROZEN)
        # An application for a character with no roster entry has nothing to expect of anybody.
        listed = {
            holder.name: (holder.roster_entry_id, holder.activity) for holder in slots.holders
        }
        assert all(listed[name] == (None, False) for name in expected.off_the_roster)
        if pending is not None:
            without = character_slots(account, exclude_application=pending)
            assert without.used == expected.used - 1
            if staff or without.used < total:  # the approval of that application goes through
                assert_slot_available(
                    account, wants_activity_requirement=False, exclude_application=pending
                )

        refusal = None
        if not staff and expected.used >= total:
            refusal = SLOTS_FULL
        elif not staff and wants_activity and expected.activity >= 1:
            refusal = ACTIVITY_SLOT_FULL
        if refusal is None:
            assert_slot_available(account, wants_activity_requirement=wants_activity)
            return
        with pytest.raises(SlotsFullError) as caught:
            assert_slot_available(account, wants_activity_requirement=wants_activity)
        assert caught.value.code == refusal
        check_the_refusal_helps(caught.value, expected)
