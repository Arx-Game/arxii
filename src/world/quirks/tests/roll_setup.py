"""Shared set-up for the tests that roll with a check context (#5381 step 3).

The journeys (``integration_tests/test_tagged_check_journeys.py``) run on the PostgreSQL
tier only. These helpers build the same people on the SQLite tier, so each roll path is
proved there on the seam a caller reaches it by.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.quirks.models import ReveriePool
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.services import ensure_canonical_check_outcome

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.traits.models import CheckOutcome


def make_room(name: str = "A Quiet Room") -> ObjectDB:
    return ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.rooms.Room")


def make_player(name: str, *, room: ObjectDB) -> ObjectDB:
    """A played character standing in ``room``, as ``JourneyCase.make_player`` builds one."""
    character = CharacterFactory(db_key=name, location=room)
    CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet__character=character)
    tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
    character.db_account = tenure.player_data.account
    character.save()
    return character


def outcome_tiers() -> dict[str, CheckOutcome]:
    """The seven result tiers by name, created at their levels."""
    return {
        name: ensure_canonical_check_outcome(name)
        for name in (*CANONICAL_OUTCOME_LEVELS, *LIFTED_OUTCOME_LEVELS)
    }


def hold(sheet: CharacterSheet, count: int) -> None:
    """Give ``sheet`` exactly ``count`` reveries."""
    ReveriePool.objects.update_or_create(character=sheet, defaults={"held": count})
