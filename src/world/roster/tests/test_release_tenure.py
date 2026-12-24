"""Two rules of giving a character up that no page can reach (#3996)."""

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import CreationProvenance, RosterType
from world.roster.seeds import ensure_rosters
from world.roster.services.activity import (
    ReleaseError,
    is_original_character,
    release_tenure,
)


def _held(provenance: str):
    """A current tenure on an Active-shelf entry with the given provenance."""
    entry = RosterEntryFactory(
        character_sheet=CharacterSheetFactory(),
        roster=RosterFactory(roster_type=RosterType.ACTIVE),
        creation_provenance=provenance,
    )
    tenure = RosterTenureFactory(roster_entry=entry)
    return entry, tenure


class ReleaseTenureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_rosters()

    def test_another_players_character_is_refused(self):
        entry, _tenure = _held(CreationProvenance.GM_TABLE)
        stranger = PlayerDataFactory()
        with self.assertRaises(ReleaseError):
            release_tenure(entry.character_sheet, player_data=stranger)
        entry.refresh_from_db()
        assert entry.roster.roster_type == RosterType.ACTIVE


class ProvenanceIsTheOcRuleTests(TestCase):
    def test_sheet_without_entry_is_not_an_original_character(self):
        assert not is_original_character(CharacterSheetFactory())
