"""Setting something off in a fight (#4154): the ``setoff`` command.

Thin over ``dispatch_player_action``, the seam the web "Set off" button uses. The command
only names the object; the action it dispatches is whichever one the combat screen would
list for that object (a world-interaction attempt, or the challenge an earlier attempt
minted for it). In a fight the dispatcher declares it as the round's action.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from actions.constants import ActionBackend
from commands.command import DispatchCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from actions.types import ActionRef, PlayerAction

_USAGE = "Usage: setoff <object> [=<action>]."

#: The cost a cast-opened entry carries on its name, "Ignite it (2 anima)" (#5503).
_CAST_COST_SUFFIX = re.compile(r" \(\d+ anima\)$")


def _names_of(action: PlayerAction) -> set[str]:
    """The names a player may type for ``action``: as listed, and without a cast's cost."""
    listed = action.display_name.lower()
    return {listed, _CAST_COST_SUFFIX.sub("", listed)}


class CmdSetOff(DispatchCommand):
    """Set off an object with a capability you have, such as a pool of lamp oil.

    Usage:
        setoff <object>
        setoff <object> = <action>   (when several of your capabilities can do it)

    In a fight this is your action for the round, and it goes off when the round
    resolves. You must be at the object's spot or one step from it.
    """

    key = "setoff"
    locks = "cmd:all()"

    def resolve_action_ref(self) -> ActionRef:
        """The ref of the one listed action that is aimed at the named object."""
        name, _, wanted = (self.args or "").partition("=")
        if not name.strip():
            raise CommandError(_USAGE)
        from world.mechanics.services import volatile_object_property  # noqa: PLC0415

        # Lines echo the name the player typed, never the object's key (#4154).
        typed = name.strip()
        target = self.search_or_raise(typed)
        # Only a volatile object is set off; any other object's actions are elsewhere.
        offered = self._actions_aimed_at(target.pk) if volatile_object_property(target) else []
        wanted = wanted.strip().lower()
        if wanted:
            offered = [a for a in offered if wanted in _names_of(a)]
        if not offered:
            msg = f"No available action sets off {typed}."
            raise CommandError(msg)
        if len(offered) > 1:
            options = ", ".join(sorted(a.display_name for a in offered))
            msg = f"Available actions for {typed}: {options}. {_USAGE}"
            raise CommandError(msg)
        return offered[0].ref

    def resolve_action_args(self) -> dict[str, Any]:
        return {}

    def _actions_aimed_at(self, target_id: int) -> list[PlayerAction]:
        """The character's listed attempts at the object: bare ones and minted challenges."""
        from actions.player_interface import get_player_actions  # noqa: PLC0415
        from world.mechanics.models import ChallengeInstance  # noqa: PLC0415

        listed = get_player_actions(self.caller)
        challenge_ids = {
            a.ref.challenge_instance_id for a in listed if a.backend == ActionBackend.CHALLENGE
        }
        minted = set(
            ChallengeInstance.objects.filter(
                pk__in=challenge_ids, target_object_id=target_id
            ).values_list("pk", flat=True)
        )
        return [
            a
            for a in listed
            if (
                a.backend == ActionBackend.WORLD_INTERACTION and a.ref.target_object_id == target_id
            )
            or (a.backend == ActionBackend.CHALLENGE and a.ref.challenge_instance_id in minted)
        ]
