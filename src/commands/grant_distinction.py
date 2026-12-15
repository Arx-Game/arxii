"""CmdGrantDistinction — GM command for post-CG distinction add/remove (#2037, #2628).

For story-earned moments where a GM adds or removes a catalog Distinction on
a character. Thin telnet face of ``GMAwardDistinctionAction``
(``actions/definitions/distinctions.py``), which goes through the
SheetUpdateRequest framework — XP is charged on the sign-based model (beneficial
costs to add, detrimental costs to remove). Requires JUNIOR-tier GM trust or
higher (or staff) — gated by the Action's ``MinimumGMLevelPrerequisite``.
The command lock is ``cmd:all()``; real authorization lives entirely in the
Action. Mirrors ``CmdGrantItem`` (``commands/grant_item.py``).
"""

from __future__ import annotations

from actions.definitions.distinctions import GMAwardDistinctionAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGrantDistinction(ArxCommand):
    """Award or remove a catalog Distinction on a character (GM).

    Grants the named distinction at rank 1 (or the given rank); a character
    who already holds it advances one rank instead. ``/remove`` sheds a
    held distinction. Catalog-only: the distinction must be an active one,
    named by its slug or its name.

    XP is charged on the sign-based model: beneficial distinctions cost XP
    to add and are free to remove; detrimental distinctions are free to add
    and cost XP to remove.

    Requires JUNIOR-tier GM trust or higher (or staff).
    """

    key = "gm grant distinction"
    aliases = []
    locks = "cmd:all()"
    help_category = "Staff"
    action = GMAwardDistinctionAction()
    forms = (Form("<target>=<distinction>", GMAwardDistinctionAction),)
