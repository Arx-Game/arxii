"""Typed exceptions for the vitals survivability pipeline.

Mirrors world.conditions.exceptions' shape: exceptions carry a user_message
attribute so callers can surface a safe, human-readable message without
str(exc) pitfalls.
"""


class NotAWoundError(Exception):
    """Raised by mend_wound() when the ConditionInstance has no WoundDetails.

    mend_wound() is a bounded-healing seam over an authored wound, not a
    general condition-severity API — calling it on a plain (non-wound)
    condition instance is a caller bug, not a recoverable game state.
    """

    user_message = "That condition isn't a mendable wound."


class DeathCheckNotAuthored(Exception):
    """Raised by roll_death_check() when the Mortal Resolve check type is not authored.

    The check type is content-repo-owned (#2698). Combat's death tier skips when it is
    missing; a caller that has no tier to skip reads this and decides for itself.
    """

    user_message = "The death check is not set up."
