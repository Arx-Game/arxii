"""Who is following whom from room to room (#6004).

A follower's leader is kept on ``ndb.following`` until logout, like an automatic walk's
token. ``Character.move_to`` is the one caller of the move functions here, so walking,
``travel`` and being sent elsewhere all keep to the same rules.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from world.conditions.services import can_perceive
from world.scenes.name_search import worn_persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona


@dataclass(frozen=True)
class Following:
    """The person followed, the face the follower saw, and the face they followed under."""

    leader: ObjectDB
    persona: Persona
    followed_as: Persona | None


def start_following(follower: ObjectDB, leader: ObjectDB, persona: Persona) -> None:
    follower.ndb.following = Following(
        leader=leader, persona=persona, followed_as=worn_persona(follower)
    )


def stop_following(follower: ObjectDB, *, tell: bool = True) -> Following | None:
    """End what ``follower`` follows, and return it; None when they followed nobody."""
    followed = follower.ndb.following
    if followed is None:
        return None
    follower.ndb.following = None
    if tell:
        follower.msg(f"You are no longer following {followed.persona.name}.")
    return followed


def followed_by(follower: ObjectDB) -> Following | None:
    """What ``follower`` follows, or None."""
    return follower.ndb.following


def is_following(follower: ObjectDB, leader: ObjectDB) -> bool:
    """Whether ``follower`` follows ``leader``, both under the faces they wear now.

    A face put on unseen ends it: going along would say whose new face it is. One put on in
    front of the other is kept up with by ``carry_following_to_face``.
    """
    followed = follower.ndb.following
    return (
        followed is not None
        and followed.leader == leader
        and followed.persona == worn_persona(leader)
        and followed.followed_as == worn_persona(follower)
    )


def carry_following_to_face(character: ObjectDB, persona: Persona) -> None:
    """Keep following going for whoever watches ``character`` put on ``persona`` (#6004).

    Called while the old face is still worn. Two people who mask in front of each other
    outside a masquerade go in together; a face put on out of sight is a stranger's.
    """
    for follower in followers_here(character):
        if is_following(follower, character) and can_perceive(follower, character):
            follower.ndb.following = replace(follower.ndb.following, persona=persona)
    followed = character.ndb.following
    if (
        followed is not None
        and is_following(character, followed.leader)
        and followed.leader.location == character.location
        and can_perceive(followed.leader, character)
    ):
        character.ndb.following = replace(followed, followed_as=persona)


def following_is_closed(follower: ObjectDB, leader: ObjectDB, *, flag: bool = False) -> bool:
    """Whether a block or an in-character mute keeps ``follower`` from following ``leader``."""
    from world.scenes.block_services import closed_request_targets  # noqa: PLC0415

    sheet, leader_sheet = follower.character_sheet, leader.character_sheet
    if sheet is None or leader_sheet is None:
        return True
    return bool(closed_request_targets(sender_sheet=sheet, target_sheets=[leader_sheet], flag=flag))


def followers_here(leader: ObjectDB) -> list[ObjectDB]:
    """Everyone in ``leader``'s room who set out to follow them, whatever face is worn now."""
    if leader.location is None:
        return []
    return [
        each
        for each in leader.location.contents_get(content_type="character")
        if each.ndb.following is not None and each.ndb.following.leader == leader
    ]


def end_following_at_logout(character: ObjectDB) -> None:
    """Forget what a character leaving the game follows, and who in the room follows them."""
    stop_following(character, tell=False)
    followers = followers_here(character)
    seen_by = followers_who_go_along(character, followers)
    for follower in followers:
        stop_following(follower, tell=follower in seen_by)


def followers_who_go_along(leader: ObjectDB, followers: list[ObjectDB]) -> list[ObjectDB]:
    """Those of ``followers`` who see ``leader`` set out under the face they follow.

    Read before the move. Somebody who cannot see the leader is not taken along and is not
    told, since either would give the departure away.
    """
    return [
        each
        for each in followers
        if is_following(each, leader)
        and can_perceive(each, leader)
        and not following_is_closed(each, leader)
    ]
