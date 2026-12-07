"""Fuzz: who is sent a like, a struggle or a goal on a character's sheet (#5381).

The maintainer's rules, from the issue (rulings 17 to 19, call 94) and its verified leak
analysis:

    17. "An entry is Private or Public."
    18. "A Private entry is seen by the player and by staff. It carries a flag that says
    whether the character shares it with chosen others."
    19. "A Public entry is a rumor or is well known. A rumor is found by digging into the
    character. A well known entry shows on the sheet."
    94. "A character who has learned it sees the entry on the sheet."

    The sheet: "Private entries go to the player and staff. A rumor goes to those who
    learned its secret. Only a well known entry is sent to everyone."

Sharing a private entry with chosen others is #4113 and is not built, so the shareable
flag opens nothing here. The oracle below is written from those rules, never read back
from the code, and every payload is the one the sheet endpoint serves.
"""

from __future__ import annotations

from dataclasses import dataclass
import json

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.services import create_quirk, update_quirk
from world.secrets.constants import EntryVisibility, PublicReach
from world.secrets.entry_visibility import VisibilityChoice, set_entry_visibility
from world.secrets.models import Secret
from world.secrets.services import grant_secret_knowledge
from world.stories.tests.played_by import play_as

GOAL = "goal"
PRIVATE, SHAREABLE, RUMOR, WELL_KNOWN = "private", "shareable", "rumor", "well_known"


@dataclass(frozen=True)
class Drawn:
    """One entry a player might hold, and whether the viewer's character learned it."""

    kind: str
    seen_by: str
    level: int
    active: bool
    viewer_learned: bool


drawn_entries = st.lists(
    st.builds(
        Drawn,
        kind=st.sampled_from([QuirkKind.LIKE, QuirkKind.STRUGGLE, GOAL]),
        seen_by=st.sampled_from([PRIVATE, SHAREABLE, RUMOR, WELL_KNOWN]),
        level=st.integers(1, 4),
        active=st.booleans(),
        viewer_learned=st.booleans(),
    ),
    max_size=6,
)


def _choice(entry: Drawn) -> VisibilityChoice:
    if entry.seen_by == RUMOR:
        return VisibilityChoice(
            visibility=EntryVisibility.PUBLIC,
            public_reach=PublicReach.RUMOR,
            secret_level=entry.level,
        )
    if entry.seen_by == WELL_KNOWN:
        return VisibilityChoice(
            visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.WELL_KNOWN
        )
    return VisibilityChoice(is_shareable=entry.seen_by == SHAREABLE)


def _token(index: int) -> tuple[str, str]:
    """A name and a description no other text on a sheet contains."""
    return f"entryname{index:03d}zq", f"entrytext{index:03d}zq"


def _hold(sheet, index: int, entry: Drawn):
    """Give ``sheet`` the drawn entry, written the way play writes it."""
    name, text = _token(index)
    if entry.kind == GOAL:
        row = CharacterGoalFactory(
            character=sheet,
            title=name,
            description=text,
            ordinal=index + 1,
            points=1,
            status=GoalStatus.ACTIVE if entry.active else GoalStatus.INACTIVE,
        )
        set_entry_visibility(row, _choice(entry))
        return row
    row = create_quirk(
        character=sheet, kind=entry.kind, name=name, description=text, visibility=_choice(entry)
    )
    if not entry.active:
        update_quirk(row, status=QuirkStatus.HIDDEN)
    return row


def _allowed(entry: Drawn, *, learned: bool) -> bool:
    """The rules as written: only an entry in use, well known to all, a rumor to a
    character who learned it, and a private entry to nobody else."""
    if not entry.active:
        return False
    if entry.seen_by == WELL_KNOWN:
        return True
    return entry.seen_by == RUMOR and learned and entry.viewer_learned


def _assert_sent_only_what_is_allowed(
    payload: dict, entries: list[Drawn], *, learned: bool
) -> None:
    # The player's own lists are never sent to anyone else.
    assert payload["goals"] == []
    assert payload["quirks"] == []
    assert payload["secrets"] == []
    shown = {row["name"] for row in payload["known_for"]}
    expected = {
        _token(index)[0] for index, entry in enumerate(entries) if _allowed(entry, learned=learned)
    }
    assert shown == expected, (shown, expected)
    for row in payload["known_for"]:
        assert set(row) == {"entry_kind", "id", "name", "description", "public_reach"}
    # Nothing of an entry the viewer may not read is anywhere in the payload: not its
    # name, not its text, and so not the words of its rumor, which repeat both.
    sent = json.dumps(payload, default=str)
    for index, entry in enumerate(entries):
        if not _allowed(entry, learned=learned):
            name, text = _token(index)
            assert name not in sent
            assert text not in sent


class WhoIsSentAnEntry(HypothesisTestCase):
    """Whatever a character holds, another viewer is sent exactly what the rules allow."""

    def _sheet(self, account, sheet) -> dict:
        client = APIClient()
        client.force_authenticate(user=account)
        response = client.get(f"/api/character-sheets/{sheet.pk}/")
        assert response.status_code == 200, response.data
        return response.data

    @settings(max_examples=30, deadline=None)
    @given(entries=drawn_entries)
    def test_private_to_nobody_else_a_rumor_to_a_knower_well_known_to_all(
        self, entries: list[Drawn]
    ) -> None:
        owner, staff = AccountFactory(), AccountFactory(is_staff=True)
        # Three other viewers: one whose character may have learned rumors, one whose
        # character has learned none, and one who plays no character at all.
        knower, onlooker, unseated = AccountFactory(), AccountFactory(), AccountFactory()
        sheet = CharacterSheetFactory()
        play_as(owner, sheet, select=True)
        knower_entry = play_as(knower, CharacterSheetFactory(), select=True)
        play_as(onlooker, CharacterSheetFactory(), select=True)

        for index, entry in enumerate(entries):
            row = _hold(sheet, index, entry)
            if entry.seen_by == RUMOR and entry.viewer_learned:
                grant_secret_knowledge(
                    roster_entry=knower_entry, secret=Secret.objects.get(pk=row.rumor_secret_id)
                )

        for viewer, learned in ((knower, True), (onlooker, False), (unseated, False)):
            _assert_sent_only_what_is_allowed(self._sheet(viewer, sheet), entries, learned=learned)

        # The player and staff read every entry, whatever it is.
        every_name = {_token(index)[0] for index in range(len(entries))}
        for viewer in (owner, staff):
            payload = self._sheet(viewer, sheet)
            own = {row["title"] for row in payload["goals"]} | {
                row["name"] for row in payload["quirks"]
            }
            assert own == every_name
            assert payload["known_for"] == []
