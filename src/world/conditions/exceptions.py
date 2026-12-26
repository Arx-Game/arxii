"""
Typed exceptions for the conditions treatment system.

These exceptions carry ``user_message`` attributes so views and serializers can
surface safe, human-readable messages to API clients without exposing internal
error details (avoids ``str(exc)`` pitfalls flagged by CodeQL).
"""

from actions.errors import TARGET_INVALID_MESSAGE, TARGET_UNAVAILABLE_MESSAGE


class TreatmentError(Exception):
    user_message = "The treatment did not work."


class TreatmentTargetMismatch(TreatmentError):
    user_message = "This treatment cannot target that effect."


class TreatmentParentMismatch(TreatmentError):
    user_message = (
        "You can't use this treatment on that effect, because the effect does not come from "
        "the condition this treatment belongs to."
    )


class WoundNotThePatients(TreatmentError):
    user_message = TARGET_INVALID_MESSAGE


class WoundNotOpen(TreatmentError):
    user_message = TARGET_UNAVAILABLE_MESSAGE


class NoSupportingBondThread(TreatmentError):
    user_message = "You need a supporting bond with the target to attempt this treatment."


class TreatmentAlreadyAttempted(TreatmentError):
    user_message = "You've already attempted this treatment on the target this scene."


class WoundAlreadyTended(TreatmentAlreadyAttempted):
    user_message = "You have already tended that wound."


class TreatmentScenePrerequisiteFailed(TreatmentError):
    user_message = "You cannot attempt this treatment right now."


class TreatmentResonanceInsufficient(TreatmentError):
    user_message = "You don't have enough resonance to attempt this."


class HelperEngagedForTreatment(TreatmentError):
    user_message = "You cannot treat someone while engaged in combat."
