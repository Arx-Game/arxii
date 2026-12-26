"""Evennia's ``help`` and ``sethelp``, each with one change.

``help <word>`` shows the command of that name before the category of that name.

``sethelp`` is staff-only and unable to change or remove an entry (#5346).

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

from django.conf import settings
from evennia.commands.command import Command
from evennia.commands.default.help import (
    CmdHelp as EvenniaCmdHelp,
    CmdSetHelp as EvenniaCmdSetHelp,
    HelpCategory,
)

from world.help.services import name_conflict

_NEW_ONLY = (
    "sethelp only adds a new help entry. Change or remove one that exists on the admin's "
    "Help entries page, which keeps the text a change replaces."
)
_ALREADY_THERE = (
    '"{name}" already has a help entry. Change it on the admin\'s Help entries page, '
    "which keeps the text a change replaces."
)


class CmdHelp(EvenniaCmdHelp):  # noqa: COMMAND_FORMS - Evennia's help reader with no Arx action
    """
    Get help.

    Usage:
      help
      help <command, topic or category>
    """

    def do_search(
        self, query: str, entries: list[Any], search_fields: list[dict[str, Any]] | None = None
    ) -> tuple[Any, list[str]]:
        """Evennia's search, except that a command beats a category of the same name.

        ``combat`` and ``travel`` are both, and the category lists other commands only.
        """
        match, suggestions = super().do_search(query, entries, search_fields)
        if isinstance(match, HelpCategory):
            prefixes = settings.CMD_IGNORE_PREFIXES
            asked = query.lstrip(prefixes)
            for entry in entries:
                if isinstance(entry, Command) and asked in {
                    name.lstrip(prefixes) for name in (entry.key, *entry.aliases)
                }:
                    return entry, suggestions
        return match, suggestions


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
