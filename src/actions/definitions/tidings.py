"""Tidings (#1450): the pull and browse face of the public-reaction feed.

Thin over ``world.tidings.services``: recent public events (deeds your societies celebrate,
scandals they whisper about) scoped to what the actor's active character would have heard. The
web offers the same feed; both read the one service.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.errors import NOT_IN_ROOM_MESSAGE, RefusalReason
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.tidings.constants import FeedItemKind

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.tidings.services import PublicFeedItem

_EMPTY = "There are no tidings circulating in your circles right now."
_LOCAL_EMPTY = "The local tidings are quiet; nothing worth repeating today."

# PLACEHOLDER flavor headers (Apostate rewrite pass; keep dash-free).
_BOARD_HEADER = "|wPinned to the notice board:|n"
_CRIER_HEADER = "|wThe crier calls out the news of the day:|n"


def _format(item: PublicFeedItem) -> str:
    if item.category:
        tag = f"|r{item.category}|n"
    elif item.kind == FeedItemKind.DEED:
        tag = "|gDEED|n"
    else:
        tag = f"|r{FeedItemKind(item.kind).label.upper()}|n"
    return f"  [{tag}] {item.subject}: {item.headline}"


@dataclass
class TidingsAction(Action):
    """The tidings of the actor's circles: the persona's societies and organizations."""

    key: str = "tidings"
    name: str = "Tidings"
    icon: str = "newspaper"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
        from world.tidings.services import public_feed_for  # noqa: PLC0415

        feed = public_feed_for(active_persona_for_sheet(actor.sheet_data))
        if not feed:
            return ActionResult(success=True, message=_EMPTY)
        lines = ["|wThe tidings of your circles:|n", *(_format(item) for item in feed)]
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class LocalTidingsAction(Action):
    """The civic-hub slice: what the notice board carries or the crier calls in this room."""

    key: str = "local_tidings"
    name: str = "Local Tidings"
    icon: str = "newspaper"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.areas.services import get_room_profile  # noqa: PLC0415
        from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
        from world.room_features.services import active_hub_feature  # noqa: PLC0415
        from world.tidings.services import hub_feed_for_room  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        feature = active_hub_feature(get_room_profile(room))
        if feature is None:
            return cannot_now(RefusalReason.NO_CIVIC_HUB)
        feed = hub_feed_for_room(room)
        if not feed:
            return ActionResult(success=True, message=_LOCAL_EMPTY)
        is_crier = feature.feature_kind.service_strategy == RoomFeatureServiceStrategy.TOWN_CRIER
        header = _CRIER_HEADER if is_crier else _BOARD_HEADER
        return ActionResult(
            success=True, message="\n".join([header, *(_format(item) for item in feed)])
        )
