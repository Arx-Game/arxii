"""The generic select command (#2665).

Resolves any PendingSelection regardless of source. The first consumer
is the Sage's weakness reading; future consumers (tarot mage, etc.) plug
into the same command.
"""

from actions.definitions.combat_selections import ListPendingSelectionsAction, SelectOptionAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSelect(ArxCommand):
    """Resolve a pending selection.

    Typed alone it lists your pending selections. Give the option's number in that list, or its
    name.

    Generic: resolves any PendingSelection regardless of source.
    The first consumer is the Sage's weakness reading (#2665).
    """

    key = "select"
    locks = "cmd:all()"
    help_category = "Combat"
    forms = (
        Form("", ListPendingSelectionsAction),
        Form("<option>", SelectOptionAction),
    )
