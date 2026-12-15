"""Consider: the narrative threat readout of an opponent in the fight the actor is in (#2716).

``consider <opponent>`` is ``study <opponent> for threat`` asked by its own verb: it is the
study action with the one input a threat reading takes, so the reading, its one roll per
opponent and its refusals are the study's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from actions.definitions.study import StudyAction
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import OpponentInFight
from actions.types import TargetFilters, TargetType


@dataclass
class ConsiderAction(StudyAction):
    """Read how dangerous an opponent of your fight is next to you."""

    inputs: ClassVar[dict[str, InputKind]] = {"opponent": Target(OpponentInFight())}

    key: str = "consider"
    name: str = "Consider"
    target_type: TargetType = TargetType.SELF
    target_kind: None = None
    target_filters: TargetFilters | None = None
