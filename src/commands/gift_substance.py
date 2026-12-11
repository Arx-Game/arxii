"""Conjuring a gift's substance with no technique (#5018, #5125): the ``conjure`` command.

Thin over ``ConjureSubstanceAction`` (``actions/definitions/gift_substance.py``), the same
seam the web "Conjure fire" buttons dispatch. Bare ``conjure`` lists her gifts with what
each would cost here; ``conjure <substance>`` conjures it; ``conjure/confirm <substance>``
goes ahead past the soulfray warning.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.constants import ActionBackend
from commands.command import DispatchCommand

if TYPE_CHECKING:
    from actions.types import ActionRef


_CONFIRM_SWITCH = "confirm"


class CmdConjure(DispatchCommand):
    """Conjure your gift's substance around you, with no technique.

    Usage:
        conjure                      (list your gifts and what each costs here)
        conjure <substance>          (for example: conjure fire)
        conjure/confirm <substance>  (go ahead past the soulfray warning)

    Each conjuring raises the Primum here by one step, for everyone while you stay. In a
    fight it is an immediate act, once a round, and not your action for the round.
    """

    key = "conjure"
    switch_options = (_CONFIRM_SWITCH,)
    takes_switches = True
    locks = "cmd:all()"

    def func(self) -> None:
        """Bare ``conjure`` lists; anything else dispatches."""
        if not (self.args or "").strip():
            self._list_offers()
            return
        super().func()

    def _list_offers(self) -> None:
        from world.magic.services.substance import conjure_offers  # noqa: PLC0415

        offers = conjure_offers(self.caller)
        if not offers:
            self.msg("You hold no gift whose substance you can conjure.")
            return
        for offer in offers:
            if offer.plan.conjures:
                self.msg(f"Your gift: {offer.plan.label} ({offer.cost_line} here)")
            else:
                self.msg(f"Your gift: {offer.plan.label} ({offer.cost_line})")

    def resolve_action_ref(self) -> ActionRef:
        from actions.types import ActionRef  # noqa: PLC0415

        return ActionRef(backend=ActionBackend.REGISTRY, registry_key="conjure_substance")

    def resolve_action_args(self) -> dict[str, Any]:
        return {
            "substance": self.args.strip(),
            "confirm_soulfray_risk": _CONFIRM_SWITCH in (self.switches or []),
        }
