"""Telnet `train technique` command (#2739): reads its line through forms.

Bare `train technique` lists the in-progress meters (``ListTechniqueMetersAction``) and
`train technique <technique>[=<ap>]` runs one session (``TrainTechniqueAction``). No business
logic lives here.
"""

from __future__ import annotations

from actions.definitions.technique_training import ListTechniqueMetersAction, TrainTechniqueAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTrain(ArxCommand):
    """Spend AP to train a technique, or see how far your training has come.

    `train technique` lists the techniques you are training and how far each has come. `train
    technique <technique>` trains, investing the default AP, and `train technique
    <technique>=<ap>` invests a specific amount of AP.
    """

    key = "train technique"
    locks = "cmd:all()"
    action = ListTechniqueMetersAction()
    forms = (
        Form("", ListTechniqueMetersAction),
        Form("<technique>[=<ap>]", TrainTechniqueAction),
    )
