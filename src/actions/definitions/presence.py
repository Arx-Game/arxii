"""Self-presence toggles (#1463, #5350): ``afk``, ``offline`` and ``online``.

Each is a thin action over the state it flips, so telnet and the web read one rule:

- ``ToggleAfkAction``: the transient "away from keyboard" marker on the puppet's ``ndb``;
- ``ToggleAppearOfflineAction``: the persistent quiet mode (``TenureDisplaySettings``);
- ``AppearOnlineAction``: forces quiet mode off.

All three are the player's own settings and never the character's, so they are open to a dead
character (``DEAD_ALLOWED_ACTION_KEYS``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.roster.models import RosterTenure

NOT_ROSTERED = "Only a character on the roster can change visibility."
NOW_AFK = "You are now marked |yaway|n. Type afk again when you're back."
NO_LONGER_AFK = "You are no longer marked away."
NOW_HIDDEN = (
    "You are now |yhidden|n and appear offline. 'where' and 'who' do not list you, and "
    "only people on your allowlist can page you. OOC messages, missions, and "
    "channels still work, and people in your room still see you. Type online to "
    "come back."
)
NO_LONGER_HIDDEN = "You are no longer hidden. You appear online again."


def _current_tenure(actor: ObjectDB) -> RosterTenure | None:  # noqa: OBJECTDB_PARAM - the acting character
    try:
        return actor.sheet_data.roster_entry.current_tenure
    except (AttributeError, ObjectDoesNotExist):
        return None


def _set_hidden(actor: ObjectDB, *, force_online: bool) -> ActionResult:  # noqa: OBJECTDB_PARAM - the acting character
    from world.roster.services.display import set_appear_offline  # noqa: PLC0415
    from world.scenes.presence import character_appears_offline  # noqa: PLC0415

    tenure = _current_tenure(actor)
    if tenure is None:
        return ActionResult(success=False, message=NOT_ROSTERED)
    target = False if force_online else not character_appears_offline(actor)
    set_appear_offline(tenure=tenure, value=target)
    return ActionResult(success=True, message=NOW_HIDDEN if target else NO_LONGER_HIDDEN)


@dataclass
class ToggleAfkAction(Action):
    """Mark yourself away, or back again. The marker lives on the puppet and clears on reload."""

    key: str = "toggle_afk"
    name: str = "Away"
    icon: str = "clock"
    category: str = "presence"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        now_afk = not actor.ndb.appear_afk
        actor.ndb.appear_afk = now_afk
        return ActionResult(success=True, message=NOW_AFK if now_afk else NO_LONGER_AFK)


@dataclass
class ToggleAppearOfflineAction(Action):
    """Appear offline, or come back online."""

    key: str = "toggle_appear_offline"
    name: str = "Appear Offline"
    icon: str = "eye-off"
    category: str = "presence"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return _set_hidden(actor, force_online=False)


@dataclass
class AppearOnlineAction(Action):
    """Come back online, whether or not you were hidden."""

    key: str = "appear_online"
    name: str = "Appear Online"
    icon: str = "eye"
    category: str = "presence"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        return _set_hidden(actor, force_online=True)
