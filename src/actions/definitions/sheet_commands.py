"""The action behind ``sheet`` (#1334, #4232, #5350): an account-level view of a character.

``sheet`` shows the overview of a character, or one section of it (``sheet/secret``,
``sheet/renown``), mirroring the web sheet's tabs. It runs before any character acts, so it is
account-authorized like the other account commands (``account_commands.py``): the account and
the object the line was typed at come from the command and never from a client.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.definitions.account_commands import AccountCommandAction, account_of
from actions.inputs.kinds import InputKind, Text

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


@dataclass
class SheetAction(AccountCommandAction):
    """Show a character's sheet overview, or a section of it when ``section`` is given."""

    key: str = "sheet"
    name: str = "Character Sheet"
    inputs: ClassVar[dict[str, InputKind]] = {
        "character": Text(optional=True),
        # Set by the form of the section's switch (``sheet/secret``), never typed by name.
        "section": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - no acting character
        from commands.account.sheet import SheetView  # noqa: PLC0415

        section = kwargs.get("section")
        view = SheetView(
            caller=kwargs.get("viewer"),
            account=account_of(kwargs),
            args=str(kwargs.get("character") or "").strip(),
        )
        return view.lines(None if section is None else str(section))
