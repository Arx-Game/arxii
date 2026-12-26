"""Conjuring a gift's substance with no technique (#5018, #5125): the ``conjure`` command.

Thin over ``ConjureSubstanceAction`` (``actions/definitions/gift_substance.py``), the same
seam the web "Conjure fire" buttons dispatch. Bare ``conjure`` lists her gifts with what
each would cost here; ``conjure <substance>`` conjures it; ``conjure/confirm <substance>``
goes ahead past the soulfray warning.
"""

from __future__ import annotations

from actions.definitions.gift_substance import ConjureSubstanceAction, ListConjureOffersAction
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdConjure(DispatchCommand):
    """Conjure your gift's substance around you, with no technique.

    To see your gifts and what each costs here, type 'conjure' by itself. To conjure a
    substance, name it, as in 'conjure fire'. 'conjure/confirm' goes ahead despite the
    soulfray warning.

    Each conjuring raises the Primum here by one step, for everyone while you stay. In a
    fight it is an immediate act, once a round, and not your action for the round.
    """

    key = "conjure"
    locks = "cmd:all()"
    forms = (
        Form("", ListConjureOffersAction),
        Form("<gift>", ConjureSubstanceAction),
    )
