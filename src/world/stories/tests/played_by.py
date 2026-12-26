"""Test setup: an account that plays a character the way a player does (#5288)."""

from evennia_extensions.models import PlayerData
from typeclasses.accounts import Account
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.events.factories import EventFactory, EventHostFactory
from world.events.models import Event
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.models import RosterEntry
from world.roster.services.selection import set_selected_entry


def play_as(account: Account, sheet: CharacterSheet, *, select: bool = False) -> RosterEntry:
    """Seat ``account`` on ``sheet`` through a current tenure, with nobody puppeting it.

    ``character.db_account`` stays None, which is what Evennia leaves behind for a
    character nobody is logged in as. ``select`` also makes it the account's selected
    character, which is who a web list page shows.
    """
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    entry = sheet.roster_entry_or_none or RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
    if select:
        set_selected_entry(player_data, entry)
    return entry


def event_hosted_by(account: Account, **event_fields: object) -> Event:
    """An event whose primary host is a character ``account`` plays."""
    sheet = CharacterSheetFactory()
    play_as(account, sheet)
    event = EventFactory(**event_fields)
    EventHostFactory(event=event, persona=sheet.primary_persona)
    return event
