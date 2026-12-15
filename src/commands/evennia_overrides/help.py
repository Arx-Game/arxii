"""Evennia's ``sethelp``, staff-only and unable to change or remove an entry (#5346).

Evennia's own command is open to any account holding its ``Helper`` permission and can
replace, extend, relock, recategorise and delete a help entry. None of that keeps the
text it replaces, and a delete takes the entry's earlier versions with it. The owner
ruled on 2026-11-29 that the command is staff-only and non-destructive: it adds a new
entry and refuses anything that would touch one that exists. An entry that exists is
changed on the admin's Help entries page or with the Edit switch on the page it explains,
both of which keep what a change replaces.
"""

from collections.abc import Generator
from typing import Any, ClassVar

from evennia.commands.default.help import CmdSetHelp as EvenniaCmdSetHelp

from world.help.services import name_conflict

_NEW_ONLY = (
    "sethelp only adds a new help entry. Change or remove one that exists on the admin's "
    "Help entries page, which keeps the text a change replaces."
)
_ALREADY_THERE = (
    '"{name}" already has a help entry. Change it on the admin\'s Help entries page, '
    "which keeps the text a change replaces."
)


class CmdSetHelp(EvenniaCmdSetHelp):  # noqa: COMMAND_FORMS - Evennia's staff help-entry command with no Arx action
    """
    Add a new help entry.

    Usage:
      sethelp <topic>[;alias;alias][,category[,locks]] = <text>

    Examples:
      sethelp lore = In the beginning was ...
      sethelp beginnings;beginning = Where your character was raised.

    This adds an entry and nothing else. To change or remove an entry that
    exists, use the admin's Help entries page: it keeps the text a change
    replaces. The mouse-over text a web page shows is written there too.
    """

    locks = "cmd:is_staff()"
    switch_options: ClassVar[tuple[str, ...]] = ()

    def func(self) -> Generator[Any, Any]:
        """Refuse a switch or a topic that exists, then let Evennia add the entry."""
        if self.switches:
            self.msg(_NEW_ONLY)
            return
        topics = [topic.strip() for topic in (self.lhslist[0] if self.lhslist else "").split(";")]
        taken = name_conflict([topic for topic in topics if topic])
        if taken is not None:
            self.msg(_ALREADY_THERE.format(name=taken))
            return
        yield from super().func()
