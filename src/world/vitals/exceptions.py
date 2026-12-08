"""Typed exceptions for the vitals survivability pipeline.

Mirrors world.conditions.exceptions' shape: exceptions carry a user_message
attribute so callers can surface a safe, human-readable message without
str(exc) pitfalls.
"""


class NotAWoundError(Exception):
    """Raised by mend_wound() when the wound belongs to a different character than the target.

    mend_wound() mends a wound on the character who bears it, so a wound of someone else
    is a caller bug, not a recoverable game state.
    """

    user_message = "That isn't a wound this character bears."


class DeathCheckNotAuthored(Exception):
    """Raised by roll_death_check() when the Mortal Resolve check type is not authored.

    The check type is content-repo-owned (#2698). Combat's death tier skips when it is
    missing; a caller that has no tier to skip reads this and decides for itself.
    """

    user_message = "The death check is not set up."
