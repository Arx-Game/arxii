"""Extracting Primum (#5125): the ``extract`` command.

Thin over ``HarvestPrimumAction`` (``actions/definitions/primum.py``), the same seam the web
Extract buttons dispatch. ``extract fire`` takes from the lair she stands in; ``extract fire
from elemental`` takes from a slain foe. Bare ``extract`` lists what she can extract here.
The field-food ``harvest`` command (``commands/agriculture.py``) is a different command.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.definitions.primum import HarvestPrimumAction, ListPrimumOffersAction
from actions.types import ActionResult
from commands.command import ArxCommand
from commands.syntax.forms import Form

if TYPE_CHECKING:
    from actions.types import DispatchResult


class CmdExtract(ArxCommand):
    """Extract Primum from a lair or from a slain creature.

    Typed alone it lists what you can extract here. To extract a substance, name it: `extract
    fire` in a lair, or `extract fire from elemental` for a slain foe.

    You are offered only the Primum you perceive. A slain creature can be extracted once, by one
    person. From a lair you get whatever it holds. Every attempt costs action points and
    fatigue, whatever you roll.
    """

    key = "extract"
    locks = "cmd:all()"
    action = HarvestPrimumAction()
    forms = (
        Form("", ListPrimumOffersAction),
        Form("<substance> from <opponent>", HarvestPrimumAction),
        Form("<substance>", HarvestPrimumAction),
    )

    def _report_form_result(self, result: DispatchResult) -> None:
        """The harvest answer, then what the source holds now, as the web answer shows it."""
        super()._report_form_result(result)
        detail = result.detail
        if isinstance(detail, ActionResult) and detail.success and detail.data:
            remaining = detail.data.get("remaining_line", "")
            if remaining:
                self.msg(remaining)
