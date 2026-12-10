"""Type definitions for check-based technique training (#2727)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.magic.models import CharacterTechnique, CharacterThreadWeavingUnlock


@dataclass(frozen=True)
class TrainingCheckResult:
    """Outcome of a check-based training session (#2727).

    Returned by resolve_training_check.
    """

    outcome_name: str
    success_level: int
    dev_point_multiplier: Decimal
    dev_points_contributed: int
    ap_spent: int
    technique_acquired: CharacterTechnique | None


@dataclass(frozen=True)
class TechniqueTeachingSources:
    """Where a technique is taught right now (#4501).

    ``academy_names`` are the organizations fronting a TRAIN offer for it;
    ``player_teacher_count`` is the number of open player teaching offers.
    """

    academy_names: tuple[str, ...]
    player_teacher_count: int

    @property
    def is_taught(self) -> bool:
        return bool(self.academy_names) or self.player_teacher_count > 0


@dataclass(frozen=True)
class LessonSkillPoints:
    """What one mapped skill gained from a lesson's roll (#4456)."""

    skill_name: str
    points: int


@dataclass(frozen=True)
class LessonBonus:
    """What a lesson's roll awarded after its unlock (#4456).

    skill_points is empty when nothing was awarded: no skill mapped, no teacher, no check
    type, or a result whose tier pays nothing. outcome_name is empty when nothing rolled.
    """

    outcome_name: str
    skill_points: tuple[LessonSkillPoints, ...]

    @property
    def total_points(self) -> int:
        return sum(entry.points for entry in self.skill_points)


NO_LESSON_BONUS = LessonBonus(outcome_name="", skill_points=())


@dataclass(frozen=True)
class LessonPurchase[Receipt]:
    """A lesson's unlock row and the bonus its roll awarded (#4456).

    Returned by accept_thread_weaving_unlock and spend_xp_on_gift_unlock.
    """

    receipt: Receipt
    bonus: LessonBonus


@dataclass(frozen=True)
class AcceptedTeachingOffer:
    """What the web answers after a weaving offer is accepted (#4456).

    The unlock row, plus the message and the bonus the accepting action produced.
    """

    unlock: CharacterThreadWeavingUnlock
    message: str
    bonus_development_points: int
