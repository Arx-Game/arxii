"""Telnet friends-list commands (#1727).

Thin wrappers over ``world.scenes.friend_services`` — the telnet face of the OOC friends list. A
friendship binds *this character's tenure* to the target character's tenure (re-roster-safe,
alt-private). No business logic here.
"""

from __future__ import annotations

from actions.definitions.friends import AddFriendAction, ListFriendsAction, RemoveFriendAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

_LOCK_ALL = "cmd:all()"


class CmdFriend(ArxCommand):
    """Add an OOC friend, a trusted RP partner.

    With the /all switch they are friended from ALL your characters, not only this one.

    You are told when a friend comes online or goes offline. A friend may also be allowed to act
    on you under the friends consent mode. Friendships are per-character: `friend/all` adds one
    for each of your characters, each removable on its own. Out-of-character, separate from IC
    relationships.
    """

    key = "+friend"
    aliases = ["friend"]
    locks = _LOCK_ALL
    forms = (Form("<target>", AddFriendAction),)


class CmdUnfriend(ArxCommand):
    """Remove an OOC friend from THIS character (your other characters keep theirs)."""

    key = "+unfriend"
    aliases = ["unfriend"]
    locks = _LOCK_ALL
    forms = (Form("<friend>", RemoveFriendAction),)


class CmdFriends(ArxCommand):
    """List the friends of your current character."""

    key = "+friends"
    aliases = ["friends"]
    locks = _LOCK_ALL
    forms = (Form("", ListFriendsAction),)
