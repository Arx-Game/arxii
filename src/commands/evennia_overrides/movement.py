"""Evennia command overrides related to movement and item manipulation."""

from __future__ import annotations

from typing import Any, ClassVar

from actions.definitions.currency import GiveCoinsAction
from actions.definitions.items import TakeOutAction
from actions.definitions.movement import DropAction, GetAction, GiveAction, HomeAction
from commands.command import ArxCommand
from commands.syntax.forms import Form
from commands.utils.argsplit import split_on_keyword


class CmdGet(ArxCommand):
    """Pick up an item from the room or take an item out of a container.

    Telnet grammars:
        ``get <item>`` / ``take <item>``                 - pick up from the room
        ``get <item> from <container>``                  - take out of a container
        ``take <item> from <container>`` (alias)
    """

    key = "get"
    aliases: ClassVar[list[str]] = ["take"]
    locks = "cmd:all()"
    action = GetAction()
    feed_kind = "item"

    def resolve_action_args(self) -> dict[str, Any]:
        args = self.require_args("Get what?")
        # ``from <container>`` form switches to TakeOutAction. Try the
        # connector form first; if it doesn't match, fall back to single-target.
        split = split_on_keyword(args, "from")
        if split:
            item_name, container_name = split
            container = self.search_or_raise(container_name)
            target = self.search_or_raise(
                item_name,
                location=container,
                not_found_msg=f"Could not find '{item_name}' in '{container_name}'.",
            )
            # Switch dispatch to TakeOutAction for this invocation. Safe because
            # ``func()`` reads ``self.action`` after ``resolve_action_args()``,
            # and Evennia instantiates commands per invocation.
            self.action = TakeOutAction()
            return {"target": target}
        return {"target": self.search_or_raise(args)}


class CmdDrop(ArxCommand):
    """Drop an item."""

    key = "drop"
    locks = "cmd:all()"
    action = DropAction()
    feed_kind = "item"

    def resolve_action_args(self) -> dict[str, Any]:
        name = self.require_args("Drop what?")
        return {"target": self.search_or_raise(name, location=self.caller)}


class CmdGive(ArxCommand):
    """Give an item to someone, or hand them coppers directly.

    An amount such as ``3s 5c`` is read as coppers first, and anything else as an item you
    carry.
    """

    key = "give"
    locks = "cmd:all()"
    action = GiveAction()
    feed_kind = "item"
    forms = (
        Form("<amount> to <recipient>", GiveCoinsAction),
        Form("<item> to <recipient>", GiveAction),
    )


class CmdHome(ArxCommand):
    """Return to your home, or set it.

    Usage:
      home        - recall to your home location
      home/set    - make the room you're standing in your home (requires owner or tenant
                    standing, directly or via family/organization/Academy standing)

    Your home is where ``home`` recalls you to; a residence defaults to the first room you
    rent or acquire until you change it here (#1514).
    """

    key = "home"
    takes_switches = True
    aliases: ClassVar[list[str]] = ["recall"]
    locks = "cmd:all()"
    action = HomeAction()

    SET_SWITCH: ClassVar[str] = "set"

    def _execute(self) -> None:
        if self.SET_SWITCH in self.switches:
            self._set_home()
            return
        super()._execute()

    def _set_home(self) -> None:
        """Delegate to ``SetPrimaryHomeAction`` (#2036) — the same seam ``room/home`` and
        the web "Set as Home" button already use. Was previously a hand-rolled
        owner/tenant check calling ``locations.services.set_residence`` directly, which
        duplicated (and drifted from) the Action's own checks: it never accepted
        org-derived standing and never wrote ``CharacterSheet.current_residence``. One
        behavior now, reached from ``home/set``, ``room/home``, and the web button alike.
        """
        from actions.definitions.locations import SetPrimaryHomeAction  # noqa: PLC0415

        result = SetPrimaryHomeAction().run(actor=self.caller)
        if result.message:
            self.msg(result.message)
