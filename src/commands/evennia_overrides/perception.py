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
from commands.utils.argsplit import split_on_keyword, split_possessive


def _run_view_command(command: ArxCommand) -> None:
    """Run a look or glance, rewriting the concealment-gate failure.

    Evennia's ``search()`` is prefix-matching and case-insensitive, so a
    probe that resolves to a real-but-concealed character reaches the action
    with a genuinely resolved target: its failure message would otherwise echo
    the object's canonical name (``target.key``), which the player never typed.
    That's a tell: an equivalent probe against a nonexistent target echoes the
    player's own unmatched input verbatim (``resolve_action_args``'s
    ``CommandError``). Rewriting the message from ``command.args`` here makes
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

    Telnet grammars:
        ``look``                          - look at the current location
        ``look <target>``                 - look at a character or object
        ``look <owner>'s <item>``         - examine an item worn on someone
        ``look <item> on <owner>``        - alternate syntax for worn items
        ``look <item> in <container>``    - examine an item inside a container
    """

    key = "look"
    aliases: ClassVar[list[str]] = ["l", "ls"]
    locks = "cmd:all()"
    arg_regex = r"\s|$"
    action = LookAction()
    feed_kind = "look"

    def resolve_action_args(self) -> dict[str, Any]:
        args = (self.args or "").strip()
        if not args:
            target = self.caller.location
            return {"target": target}

        # Try drilled forms first; if any matches the regex but the
        # owner/container can't be found, fall through to plain search on
        # the full args. This keeps three classes of input working:
        #   - Apostrophe names (``L'Aurelia`` → owner ``L`` not found,
        #     fall through to plain search)
        #   - ``look bob in armor`` when "armor" isn't a real container
        #     (intent: look at bob)
        #   - Items literally named ``bob's hat`` when no character bob
        #     is present
        # Drilled forms - try in order, fall through to plain look on no match.
        if possessive := split_possessive(args):
            owner_name, item_name = possessive
            result = self._try_dispatch_at_owner(owner_name, item_name)
            if result is not None:
                return result
        if split := split_on_keyword(args, "on"):
            item_name, owner_name = split
            result = self._try_dispatch_at_owner(owner_name, item_name)
            if result is not None:
                return result
        if split := split_on_keyword(args, "in"):
            item_name, container_name = split
            result = self._try_dispatch_at_container(container_name, item_name)
            if result is not None:
                return result

        # Plain look — falls through to LookAction. The quiet search answers an
        # absent name once (#3657 tranche 9: Evennia's own search had said
        # "Could not find" and the raised error said it again, the double line
        # tranche 8 took off every other verb), in the same words the
        # concealed-target rewrite in ``_execute`` uses, so the two stay
        # indistinguishable.
        return {"target": self.search_or_raise(args)}

    def _execute(self) -> None:
        _run_view_command(self)

    def _try_dispatch_at_owner(
        self,
        owner_name: str,
        item_name: str,
    ) -> dict[str, Any] | None:
        """Resolve owner and switch to LookAtItemAction; return ``None`` to fall through.

        Uses ``quiet=True`` so failed lookups don't message the user — the
        caller will retry as a plain search. ``quiet=True`` returns a
        list; when multiple match we pick the first (same heuristic
        Evennia would use after disambiguation).
        """
        results = self.caller.search(owner_name, quiet=True)
        if not results:
            return None
        owner = results[0] if isinstance(results, list) else results
        if owner != self.caller and not self._can_perceive(owner):
            # Treat a concealed-and-undetected owner exactly like a nonexistent
            # one — fall through to the plain-search path so the two are
            # indistinguishable (#1225; mirrors the LookAction target gate).
            return None
        # Switch dispatch to LookAtItemAction. Safe because ``func()`` reads
        # ``self.action`` after ``resolve_action_args()``, and Evennia
        # instantiates commands per invocation.
        self.action = LookAtItemAction()
        return {"owner_id": owner.pk, "item_name": item_name}

    def _try_dispatch_at_container(
        self,
        container_name: str,
        item_name: str,
    ) -> dict[str, Any] | None:
        """Resolve container and switch to LookAtItemAction; return ``None`` to fall through."""
        results = self.caller.search(container_name, quiet=True)
        if not results:
            return None
        container = results[0] if isinstance(results, list) else results
        if container != self.caller and not self._can_perceive(container):
            # Same treatment as the owner path — a concealed container falls
            # through to plain search rather than dispatching (#1225).
            return None
        self.action = LookAtItemAction()
        return {"container_id": container.pk, "item_name": item_name}

    def _can_perceive(self, target: Any) -> bool:
        """Thin wrapper around ``can_perceive`` for the drilled-form dispatch gates."""
        from world.conditions.services import can_perceive  # noqa: PLC0415

        return can_perceive(self.caller, target)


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
