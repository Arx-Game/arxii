"""A character's live presence, read from the sessions that puppet it (#4321).

``players_away`` is what a fight or a battle that waits for a lost connection reads (#5770).
``player_is_away`` also counts a player who is connected but not at the keyboard (#5840).

Presence is a server fact. A browser tab knows only about the socket it opened
itself, so a second tab, or a second computer, used to say "Not in the world"
about a character standing in a room. These two functions are what the roster
``mine`` payload and the disconnect endpoint read, and they read Evennia's own
session handler, never a column: a character is in the world while at least one
session puppets it, and nowhere else is that recorded.

Both run inside the Evennia Server process, where the web server lives, so the
``ObjectSessionHandler`` on a character (``character.sessions``) resolves against
the live ``SESSION_HANDLER``. ``world.scenes.presence.who_listing`` reads the same
handler from a view for the Who tab.
"""

from __future__ import annotations

from time import time
from typing import TYPE_CHECKING

from evennia.utils.utils import iter_to_str

from world.scenes.presence import IDLE_ACTIVE, idle_state, session_idle_seconds

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet

#: The close reason handed to every session a disconnect-everywhere closes. The
#: web client reads it as leaving the world (``SERVER_QUIT_CLOSE_REASONS`` in
#: ``frontend/src/hooks/types.ts``, the set Evennia's ``CmdQuit`` gives), so a
#: tab whose socket is closed this way ends its session and goes to the Hall
#: exactly as a typed ``quit`` does. No new reason, no new frame type.
QUIT_REASON = "quit"


def session_count(character: ObjectDB) -> int:  # noqa: OBJECTDB_PARAM
    """How many sessions puppet ``character`` right now.

    ObjectDB on purpose: the sessions hang off Evennia's object, and the roster
    serializer hands in ``character_sheet.character`` straight from the row.
    """
    return character.sessions.count()


def room_name(character: ObjectDB) -> str | None:  # noqa: OBJECTDB_PARAM
    """The name of the room ``character`` stands in while puppeted, else None.

    ObjectDB on purpose, for the same reason as ``session_count``. An
    unpuppeted character may still hold a location (Evennia leaves it there
    until the next puppet moves it), and that is not presence, so the room is
    reported only while a session puppets the character.
    """
    if not character.sessions.count():
        return None
    location = character.location
    return location.key if location is not None else None


def players_away(
    seated: Iterable[CharacterSheet], *, waited_for_only: bool = True
) -> dict[int, list[CharacterSheet]]:
    """Whom the fight these characters are seated in waits for (#5770).

    The characters whose player is away and who could still act, by the player's account id.
    A player is here while a session puppets any character of theirs in ``seated``: a second
    tab or a telnet client beside the browser counts, and so does their other character in
    the same fight. A session on a character outside the fight does not, since from there
    nobody can act in it. A character who is down or dead is not waited for, nor is a
    character nobody plays. A story NPC is waited for once it has left the grid with its
    player (#6006): in no room, it can neither act nor be struck. One that stands there
    unplayed, where a GM placed it, is not. ``waited_for_only=False`` asks about the connection
    alone, and so keeps a character who is down and an NPC that stands unplayed.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415
    from world.roster.services.npc_lending import current_player_of  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    here: set[int] = set()
    away: dict[int, list[CharacterSheet]] = {}
    for sheet in seated:
        player = current_player_of(sheet)
        if player is None:
            continue
        if sheet.character.sessions.all():
            here.add(player.pk)
        elif not waited_for_only or (
            (sheet.character.location is None or is_player_character(sheet)) and can_act(sheet)
        ):
            away.setdefault(player.pk, []).append(sheet)
    return {player_id: sheets for player_id, sheets in away.items() if player_id not in here}


def player_is_away(sheet: CharacterSheet, *, seated: Iterable[CharacterSheet] = ()) -> bool:
    """Whether the player of ``sheet`` is away from it (#5840).

    Away is no connection (``players_away``), or connections that are all quiet: each one is on
    a character marked `afk` or has had no input for as long as the Who list calls idle. As in
    ``players_away``, the player's other characters in ``seated`` count, so one of them in use
    means the player is here. A character nobody plays has no player to be away.
    """
    from world.roster.services.npc_lending import current_player_of  # noqa: PLC0415

    player = current_player_of(sheet)
    if player is None:
        return False
    theirs = [sheet]
    for other in seated:
        holder = current_player_of(other)
        if other.pk != sheet.pk and holder is not None and holder.pk == player.pk:
            theirs.append(other)
    if player.pk in players_away(theirs, waited_for_only=False):
        return True
    now = time()
    return all(
        idle_state(one.character, session_idle_seconds(session, now)) != IDLE_ACTIVE
        for one in theirs
        for session in one.character.sessions.all()
    )


def pause_line(what: str, names: list[str]) -> str:
    """What telnet says: "The fight is paused. The fight waits for Wynn and Tobias."."""
    line = f"The {what} is paused."
    if not names:
        return line
    return f"{line} The {what} waits for {iter_to_str(names, endsep=', and')}."


def disconnect_everywhere(character: ObjectDB) -> int:  # noqa: OBJECTDB_PARAM
    """Close every session puppeting ``character`` and return how many closed.

    ObjectDB on purpose, for the same reason as ``session_count``. Each session
    is closed with ``QUIT_REASON``; the last one going is what unpuppets the
    character (Evennia's own rule, the same one a typed ``quit`` relies on), so
    the character leaves the grid rather than standing there unpiloted.
    """
    from evennia import SESSION_HANDLER  # noqa: PLC0415

    sessions = list(character.sessions.all())
    for session in sessions:
        SESSION_HANDLER.disconnect(session, reason=QUIT_REASON)
    return len(sessions)
