"""Training outcome award model for check-based technique learning (#2727).

TrainingOutcomeAward: per-CheckOutcome-tier dev-point multiplier, read by
resolve_training_check. Reuses the OutcomeTierAward abstract base.
"""

from django.db import models

from world.checks.models import OutcomeTierAward


class TrainingOutcomeAward(OutcomeTierAward):
    """Dev-point multiplier per CheckOutcome tier for technique training (#2727).

    Read by resolve_training_check; a missing row yields multiplier 0.0
    (a content gap, not a crash). Staff-tunable — no hardcoded multipliers
    in service code.
    """

    dev_point_multiplier = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        help_text=(
            "Multiplier on the learner's AP investment for this outcome tier. "
            "0.00 = no progress (AP wasted); 1.00 = full; 1.50 = bonus."
        ),
    )

    def __str__(self) -> str:
        return f"{self.outcome_tier}: x{self.dev_point_multiplier}"


class LessonOutcomeAward(OutcomeTierAward):
    """Bonus development points per CheckOutcome tier for a teaching lesson (#4456).

    Read by ``award_lesson_bonus`` after a weaving lesson or a Gift unlock. The number is
    absolute: a lesson invests no action points for a multiplier to scale. A tier with no
    row awards 0 (a content gap, not a crash). The XP price of a lesson never reads this.
    """

    bonus_development_points = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Development points this result adds, split across the skills mapped to the "
            "lesson (weaving or Gift learning). 0 awards none. The XP price is never "
            "changed by the roll."
        ),
    )

    class Meta(OutcomeTierAward.Meta):
        verbose_name = "Lesson outcome award"

    def __str__(self) -> str:
        return f"{self.outcome_tier}: +{self.bonus_development_points} development points"
