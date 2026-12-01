"""Fuzz: who is sent the modifiers of a recorded roll (#5373, rule 18).

The maintainer's rule: "Outcome, difficulty, but not modifiers." Other people see the outcome
and the difficulty of a roll, and the list of what went into it belongs to the roller and to
staff.

The property is generated over a recorded roll with a set of modifier rows of every
``ModifierSourceKind`` (the enum is iterated, so a kind added later is generated too), read
back through the real serializers with a real request for four readers: the roller, another
player in the game, a staff account and an account with no relation to the roll. The roll's
author, the readers and the check live once in ``setUpTestData`` (a Hypothesis test's own
``setUp`` runs outside any transaction, so it would leak rows between examples); each example
records its own roll, which is rolled back with the example.

Two of the properties say who is shown a row without asking the serializers' own visibility
function: a reader who is neither the roller nor staff is shown none, and a roller who is
not staff is shown none of a kind in the staff-only set, read from the constant that
defines it.
"""

from __future__ import annotations

import json

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, force_authenticate

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSize, ModifierSourceKind
from world.checks.display import STAFF_ONLY_SOURCE_KINDS, visible_modifier_rows
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.serializers import CheckLineSerializer, ConsequenceOutcomeSerializer
from world.checks.services import record_consequence_outcome
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory

#: Every kind a row can carry, read off the enum.
KINDS = list(ModifierSourceKind)

#: A row's own size, or none for a row stored as plain points.
SIZES = [None, *(size.value for size in ModifierSize)]

#: A row's worth in points: a bonus or a penalty, never nothing.
values = st.one_of(st.integers(min_value=-40, max_value=-1), st.integers(min_value=1, max_value=40))

#: The rows of one recorded roll: a kind, a worth and an optional size each.
row_sets = st.lists(
    st.tuples(st.sampled_from(KINDS), values, st.sampled_from(SIZES)),
    max_size=14,
)


def _played_by_a_new_account(name: str):
    """A character held by an account through an open tenure; returns (sheet, account)."""
    character = CharacterFactory(db_key=name)
    sheet = CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet=sheet)
    tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
    return sheet, tenure.player_data.account


def _modifiers_in(payload: object) -> list[str]:
    """The labels of the ``modifiers`` list of one serialized roll."""
    assert isinstance(payload, dict)
    return [row["label"] for row in payload["modifiers"]]


def _keys_in(value: object) -> set[str]:
    """Every dictionary key anywhere inside ``value``."""
    if isinstance(value, dict):
        found = set(value)
        for inner in value.values():
            found |= _keys_in(inner)
        return found
    if isinstance(value, (list, tuple)):
        found = set()
        for inner in value:
            found |= _keys_in(inner)
        return found
    return set()


class ModifiersReachOnlyTheRollerAndStaff(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.roller_sheet, cls.roller = _played_by_a_new_account("<roller>")
        _other_sheet, cls.other_player = _played_by_a_new_account("<onlooker>")
        cls.staff = AccountFactory(username="staff_reader", is_staff=True)
        cls.stranger = AccountFactory(username="unrelated_reader")
        cls.check_type = CheckTypeFactory(name="<test check>")
        cls.interaction = InteractionFactory()

    def _record(self, rows: list[tuple[str, int, int | None]]) -> ConsequenceOutcome:
        breakdown = ModifierBreakdown(
            contributions=[
                ModifierContribution(
                    source_kind=kind,
                    source_label=f"<row {index}>",
                    value=value,
                    size=size,
                )
                for index, (kind, value, size) in enumerate(rows)
            ]
        )
        return record_consequence_outcome(
            self.roller_sheet,
            self.check_type,
            None,
            None,
            breakdown,
            action_interaction=self.interaction,
        )

    @staticmethod
    def _context(reader) -> dict[str, Request]:
        request = APIRequestFactory().get("/api/checks/consequence-outcomes/")
        force_authenticate(request, user=reader)
        return {"request": Request(request)}

    def _full_payload(self, outcome: ConsequenceOutcome, reader) -> dict:
        data = ConsequenceOutcomeSerializer(
            [outcome], many=True, context=self._context(reader)
        ).data
        return data[0]

    @given(row_sets)
    @example([])
    @example([(kind, 3, None) for kind in ModifierSourceKind])
    @example([(kind, -3, min(ModifierSize).value) for kind in ModifierSourceKind])
    @settings(max_examples=40, deadline=None)
    def test_no_payload_sent_to_anyone_but_the_roller_or_staff_carries_a_modifier_row(
        self, rows: list[tuple[str, int, int | None]]
    ) -> None:
        """No payload sent to anyone but the roller or staff carries a modifier row, and no payload carries a row the stored outcome's serializer would hide from its reader (rule 18)."""  # noqa: E501 - the statement is quoted verbatim on one line
        outcome = self._record(rows)
        stored = list(outcome.modifiers.all())
        self.assertEqual(len(stored), len(rows))

        # The reader, whether they are staff, and whether they are the roller.
        readers = {
            "the roller": (self.roller, False, True),
            "another player": (self.other_player, False, False),
            "a staff account": (self.staff, True, False),
            "an unrelated account": (self.stranger, False, False),
        }
        for who, (reader, is_staff, is_roller) in readers.items():
            payload = self._full_payload(outcome, reader)
            shown = _modifiers_in(payload)
            allowed = [
                row.source_label
                for row in visible_modifier_rows(stored, is_staff=is_staff, is_roller=is_roller)
            ]

            self.assertNotIn("modifier_total", _keys_in(payload), who)
            self.assertLessEqual(set(shown), set(allowed), who)
            if is_staff or is_roller:
                self.assertEqual(sorted(shown), sorted(allowed), who)
            else:
                self.assertEqual(shown, [], who)

            line = CheckLineSerializer(outcome, context=self._context(reader)).data
            self.assertNotIn("modifiers", line, who)
            self.assertNotIn("modifier_total", _keys_in(line), who)

    def _everything_sent_to(self, outcome: ConsequenceOutcome, reader) -> str:
        """The full payload and the feed line of ``outcome`` as ``reader`` is sent them."""
        line = CheckLineSerializer(outcome, context=self._context(reader)).data
        return json.dumps([self._full_payload(outcome, reader), line], default=str)

    @given(row_sets)
    @example([(kind, 3, None) for kind in ModifierSourceKind])
    @example([(kind, -3, min(ModifierSize).value) for kind in ModifierSourceKind])
    @settings(max_examples=40, deadline=None)
    def test_a_reader_who_is_neither_the_roller_nor_staff_is_shown_no_modifier_row(
        self, rows: list[tuple[str, int, int | None]]
    ) -> None:
        """Outcome and difficulty, never the modifiers, for anyone but the roller and staff."""
        outcome = self._record(rows)

        for who, reader in (
            ("another player", self.other_player),
            ("an unrelated account", self.stranger),
        ):
            self.assertEqual(_modifiers_in(self._full_payload(outcome, reader)), [], who)
            sent = self._everything_sent_to(outcome, reader)
            for index in range(len(rows)):
                self.assertNotIn(f"<row {index}>", sent, who)

    @given(row_sets)
    @example([(kind, 3, None) for kind in ModifierSourceKind])
    @example([(kind, -3, min(ModifierSize).value) for kind in ModifierSourceKind])
    @settings(max_examples=40, deadline=None)
    def test_a_roller_who_is_not_staff_is_shown_no_row_of_a_staff_only_kind(
        self, rows: list[tuple[str, int, int | None]]
    ) -> None:
        """A row of a staff-only kind is not sent to the roller who is not staff."""
        self.assertTrue(STAFF_ONLY_SOURCE_KINDS)
        outcome = self._record(rows)

        sent = self._everything_sent_to(outcome, self.roller)

        for index, (kind, _value, _size) in enumerate(rows):
            if kind in STAFF_ONLY_SOURCE_KINDS:
                self.assertNotIn(f"<row {index}>", sent)
