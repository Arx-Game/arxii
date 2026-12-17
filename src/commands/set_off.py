"""Setting something off in a fight (#4154): the ``apply`` command.

Thin over ``dispatch_player_action``, the seam the web "Set off" button uses. The command
names the capability and the object; the action it dispatches is whichever one the combat
screen would list for that object and capability (a world-interaction attempt, or the
challenge an earlier attempt minted for it). In a fight the dispatcher declares it as the
round's action.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.constants import ActionBackend
from actions.errors import InputRefused
from actions.inputs.binding import find_named
from actions.inputs.shapes import Present
from actions.types import PersonInput
from commands.command import DispatchCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from actions.types import ActionRef, PlayerAction

_USAGE = "Usage: apply <capability> to <object>."


class CmdSetOff(DispatchCommand):  # noqa: COMMAND_FORMS - the action it runs is chosen at run time from the actions listed for the named object and capability (a world-interaction attempt or a minted challenge), so no single action exists to name in a form
    """Apply a capability you have to an object, such as fire to a pool of lamp oil.

    In a fight this is your action for the round, and it goes off when the round
    resolves. You must be at the object's spot or one step from it.
    """

    key = "apply"
    locks = "cmd:all()"

    def resolve_action_ref(self) -> ActionRef:
        """The ref of the one listed action that is aimed at the named object."""
        wanted, _, name = (self.args or "").partition(" to ")
        if not name.strip() or not wanted.strip():
            raise CommandError(_USAGE)
        from world.mechanics.services import volatile_object_property  # noqa: PLC0415

        # Lines echo the name the player typed, never the object's key (#4154).
        typed = name.strip()
        try:
            found = find_named(self.caller, Present(), typed)
        except InputRefused as refused:
            raise CommandError(refused.user_message, plain=True) from refused
        target = found.character if isinstance(found, PersonInput) else found
        # Only a volatile object is set off; any other object's actions are elsewhere.
        offered = self._actions_aimed_at(target.pk) if volatile_object_property(target) else []
        capability = wanted.strip().lower()
        names = self._capability_names(offered)
        offered = [a for a in offered if names[id(a)].lower() == capability]
        if not offered:
            msg = f"No available action applies {wanted.strip()} to {typed}."
            raise CommandError(msg)
        if len(offered) > 1:
            options = ", ".join(sorted(a.display_name for a in offered))
            msg = f"Available actions for {typed}: {options}. {_USAGE}"
            raise CommandError(msg)
        return offered[0].ref

    @staticmethod
    def _capability_names(actions: list[PlayerAction]) -> dict[int, str]:
        """The capability each listed action applies, by the action's ``id()``, in two queries."""
        from world.mechanics.models import Application, ChallengeApproach  # noqa: PLC0415

        approach_ids = {a.ref.approach_id for a in actions if a.backend == ActionBackend.CHALLENGE}
        application_ids = {
            a.ref.application_id for a in actions if a.backend != ActionBackend.CHALLENGE
        }
        by_approach = dict(
            ChallengeApproach.objects.filter(pk__in=approach_ids).values_list(
                "pk", "application__capability__name"
            )
        )
        by_application = dict(
            Application.objects.filter(pk__in=application_ids).values_list("pk", "capability__name")
        )
        return {
            id(a): (
                by_approach[a.ref.approach_id]
                if a.backend == ActionBackend.CHALLENGE
                else by_application[a.ref.application_id]
            )
            for a in actions
        }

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
