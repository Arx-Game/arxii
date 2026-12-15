"""Evennia command overrides related to perception."""

from __future__ import annotations

from typing import Any, ClassVar

from actions.definitions.perception import (
    GlanceAction,
    InventoryAction,
    LookAction,
    LookAtItemAction,
)
from actions.types import ActionResult
from commands.command import ArxCommand
from commands.syntax.forms import Form


def _run_view_command(command: ArxCommand) -> None:
    """Run a look or glance, rewriting the concealment-gate failure.

    Evennia's ``search()`` is prefix-matching and case-insensitive, so a
    probe that resolves to a real-but-concealed character reaches the action
    with a genuinely resolved target: the action's "You can't see them from here."
    would then differ from the answer for a nonexistent target, which echoes the
    player's own unmatched input (``resolve_action_args``'s ``CommandError``),
    and that difference is a tell. Rewriting the message from ``command.args`` here makes
    the two indistinguishable (#1225 review fix), only for a plain look or
    glance (the drilled item forms switch ``command.action`` and already fall
    through to plain search on a concealed owner/container, never reaching
    this failure path).
    """
    args = (command.args or "").strip()
    kwargs = command.resolve_action_args()
    result = command.action.run(actor=command.caller, **kwargs)
    if (
        not result.success
        and isinstance(command.action, (LookAction, GlanceAction))
        and kwargs.get("target") not in (command.caller, command.caller.location)
    ):
        result = ActionResult(success=False, message=f"Could not find '{args}'.")
    if result.message:
        # Typed ``look`` on success, ``error`` on failure (#3856): the
        # concealed-target rewrite above must stay indistinguishable from the
        # absent-target CommandError on the wire, type included.
        command.send_result(result.message, failed=not result.success)


class CmdLook(ArxCommand):
    """Examine a location, character, or item.

    Looking at a character, an item or a part of a room is one look. ``look <owner>'s <item>``
    and ``look <item> on <owner>`` examine an item worn on someone, and ``look <item> in
    <container>`` one inside an open container.
    """

    key = "look"
    aliases: ClassVar[list[str]] = ["l", "ls"]
    locks = "cmd:all()"
    arg_regex = r"\s|$"
    action = LookAction()
    feed_kind = "look"
    forms = (
        Form("", LookAction),
        Form("<owner>'s <item>", LookAtItemAction),
        Form("<item> on <owner>", LookAtItemAction),
        Form("<item> in <container>", LookAtItemAction),
        Form("<target>", LookAction),
    )


class CmdGlance(ArxCommand):
    """Take a short look: physical details and health.

    Telnet grammars:
        ``glance``                        - glance at the current location
        ``glance <target>``               - glance at a character or object
    """

    key = "glance"
    locks = "cmd:all()"
    arg_regex = r"\s|$"
    action = GlanceAction()
    feed_kind = "look"

    def resolve_action_args(self) -> dict[str, Any]:
        args = (self.args or "").strip()
        if not args:
            return {"target": self.caller.location}
        return {"target": self.search_or_raise(args)}

    def _execute(self) -> None:
        _run_view_command(self)


class CmdInventory(ArxCommand):
    """View inventory."""

    key = "inventory"
    aliases: ClassVar[list[str]] = ["inv", "i"]
    locks = "cmd:all()"
    action = InventoryAction()
