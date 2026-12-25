class StoryError(Exception):
    """Base class for stories-app user-facing errors."""

    _SAFE_MESSAGE = "A story system error occurred."

    @property
    def user_message(self) -> str:
        return self._SAFE_MESSAGE


class BeatNotResolvableError(StoryError):
    _SAFE_MESSAGE = "This beat cannot be resolved in its current state."


class NoEligibleTransitionError(StoryError):
    _SAFE_MESSAGE = "There is no transition available to advance this episode."


class ProgressionRequirementNotMetError(StoryError):
    _SAFE_MESSAGE = "Progression requirements for this episode are not yet met."


class AssistantClaimError(StoryError):
    _SAFE_MESSAGE = "An assistant GM claim operation failed."


class BeatNotAGMEligibleError(AssistantClaimError):
    _SAFE_MESSAGE = "This beat is not flagged as available for Assistant GM claims."


class ClaimNotApprovableError(AssistantClaimError):
    _SAFE_MESSAGE = "This claim is not in a state where it can be approved or rejected."


class ClaimApprovalPermissionError(AssistantClaimError):
    _SAFE_MESSAGE = "Only the Lead GM or Staff can approve or reject this claim."


class ClaimStateTransitionError(AssistantClaimError):
    _SAFE_MESSAGE = "This claim cannot transition to the requested state."


class SessionRequestNotOpenError(StoryError):
    _SAFE_MESSAGE = "This session request cannot be scheduled in its current state."


class StoryGMOfferError(StoryError):
    _SAFE_MESSAGE = "This story-GM offer cannot be processed in its current state."
    #: A story with a table is neither offered nor taken by an old offer.
    HAS_A_TABLE = "Withdraw from the current GM's table before offering this story to another GM."


class StoryGMOfferWaitingError(StoryGMOfferError):
    """Raised for a second offer of a story to a GM who has one waiting."""

    _SAFE_MESSAGE = "An offer of this story to this GM is already waiting."


class GroupStoryRequestError(StoryError):
    _SAFE_MESSAGE = "This group story request cannot be processed in its current state."


class StoryNotAssignedError(StoryError):
    """Raised when creating progress against an UNASSIGNED story."""

    _SAFE_MESSAGE = (
        "This story has no owner assigned yet and cannot be run. "
        "Assign it to a character, group, or global owner first."
    )


class StoryNotStartableError(StoryError):
    """Raised when a story cannot be started on an episode: no run to place, one under way, a
    story that ended, or an episode it has already played."""

    NO_PROGRESS = "No active progress record found for this story."
    UNDER_WAY = "This story is already on an episode."
    ENDED = "This story has ended."
    PLAYED = "This episode has already been resolved."

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self._message = message

    @property
    def user_message(self) -> str:
        return self._message


class MaturityPromotionError(StoryError):
    """Raised when a node fails its maturity-promotion validation."""

    _SAFE_MESSAGE = (
        "This episode is not ready to be promoted to Plot. It needs a "
        "resting conclusion and either an outbound transition or an "
        "explicit ending."
    )


class CustodyClearanceError(StoryError):
    """Base class for CustodyClearance lifecycle errors (#2001)."""

    _SAFE_MESSAGE = "This custody clearance request cannot be processed."


class CustodyClearanceStateError(CustodyClearanceError):
    """Raised when a lifecycle transition is attempted from an ineligible status."""

    _SAFE_MESSAGE = "This clearance is not in a state that allows that action."


class CustodyClearanceAuthorityError(CustodyClearanceError):
    """Raised when the acting account/GM lacks custodian or staff authority."""

    _SAFE_MESSAGE = "You are not authorized to act on this custody clearance."


class CrossoverError(StoryError):
    """Base class for CrossoverInvite lifecycle errors (#2002)."""

    _SAFE_MESSAGE = "This crossover invite cannot be processed."


class CrossoverAuthorityError(CrossoverError):
    """Raised when the acting account lacks the required Lead-GM/sender authority."""

    _SAFE_MESSAGE = "You are not authorized to act on this crossover invite."


class CrossoverEventAuthorityError(CrossoverAuthorityError):
    """Raised when a GM invites a story to an event they do not run (#5034)."""

    _SAFE_MESSAGE = "Only the event's host, a GM of its scene, or staff may invite a story to it."


class CrossoverStateError(CrossoverError):
    """Raised when a lifecycle transition is attempted from an ineligible state
    (not PENDING, duplicate pending, episode mismatch, no episode to link)."""

    _SAFE_MESSAGE = "This crossover invite is not in a state that allows that action."


class EraAdvanceError(StoryError):
    """Raised when an era lifecycle transition is not permitted."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self._message = message

    @property
    def user_message(self) -> str:
        return self._message
