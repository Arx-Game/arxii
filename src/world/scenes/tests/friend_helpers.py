"""Put one player's character on another's friends list, for tests of what friends may see."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.roster.factories import RosterTenureFactory
from world.roster.models import RosterTenure
from world.roster.services.selection import set_selected_entry
from world.scenes.friend_services import add_friend

if TYPE_CHECKING:
    from evennia_extensions.models import PlayerData


def befriend(owner: PlayerData, friend: PlayerData) -> None:
    """The owner's character friends the character ``friend``'s player is on (#5403)."""
    owner_tenure = RosterTenure.objects.filter(player_data=owner, end_date__isnull=True).first()
    friend_tenure = RosterTenure.objects.filter(player_data=friend, end_date__isnull=True).first()
    if friend_tenure is None:
        friend_tenure = RosterTenureFactory(player_data=friend)
    set_selected_entry(friend, friend_tenure.roster_entry)
    add_friend(friender_tenure=owner_tenure, friend_tenure=friend_tenure)
