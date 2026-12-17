"""The notice board in the actor's room, and a posting on it (#3286, #5350).

``room_board`` is the one place the room's board is found (the room needs an active notice
board feature); ``visible_room_posts`` is the listing a player numbers from, with the posts of
blocked and muted authors left out. ``BoardPostNumbered`` is the shape of a posting: typed, it
is the number the listing shows; sent by the web, it is the posting's own id.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.boards.models import Board, BoardPost


def room_board(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Board | None:
    """The location board of the actor's room, made on first use, or None when the room has
    no notice board feature."""
    from world.areas.services import get_room_profile  # noqa: PLC0415
    from world.boards.services import get_or_create_location_board  # noqa: PLC0415
    from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
    from world.room_features.services import active_hub_feature  # noqa: PLC0415

    if actor.location is None:
        return None
    room_profile = get_room_profile(actor.location)
    hub = active_hub_feature(room_profile)
    if hub is None or hub.feature_kind.service_strategy != RoomFeatureServiceStrategy.NOTICE_BOARD:
        return None
    return get_or_create_location_board(room_profile)


def visible_room_posts(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    board: Board,
) -> list[BoardPost]:
    """The postings on ``board`` the actor sees, in the order the listing numbers them."""
    from world.boards.services import (  # noqa: PLC0415
        exclude_blocked_and_muted_board_authors,
        visible_posts_for_board,
    )

    posts = exclude_blocked_and_muted_board_authors(
        visible_posts_for_board(board), viewer_account=actor.account
    )
    return list(posts)


@dataclass(frozen=True)
class BoardPostNumbered(Shape):
    """A posting on the board in the actor's room, by the number the listing shows.

    The web sends the posting's id as ``<name>_id`` from any board it has open (an
    organisation's too), so a sent id is checked only for being a posting; who may act on it is
    the board service's rule.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.boards.models import BoardPost  # noqa: PLC0415

        return isinstance(value, BoardPost) and value.pk is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        board = room_board(actor)
        if board is None or not (typed.isascii() and typed.isdigit()):
            return []
        posts = visible_room_posts(actor, board)
        number = int(typed)
        return [posts[number - 1]] if 1 <= number <= len(posts) else []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.boards.models import BoardPost  # noqa: PLC0415

        post_id = id_kwarg(raw_id)
        if post_id is None:
            return None
        return (
            BoardPost.objects.filter(pk=post_id).select_related("board", "author_persona").first()
        )
