"""Staff canon-review queue actions (#2003, #5350).

Thin actions over ``world.stories.services.canon_review``, the service the web
``CanonReviewViewSet`` calls. Staff only, matching the API's ``IsAdminUser``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.kwarg_parsing import acting_account
from actions.prerequisites import Prerequisite, StaffOnlyPrerequisite
from actions.types import ActionResult, TargetType
from world.stories.constants import CanonReviewStatus
from world.stories.models import CanonReview

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

NO_PENDING_REVIEWS = "No pending canon reviews."
NOT_PENDING = "That canon review is not pending."


def _reviews(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return CanonReview.objects.select_related("story")


REVIEW = NamedRow(CanonReview, _reviews, name_field="story.title")


@dataclass
class ListCanonReviewsAction(Action):
    """List the pending canon reviews, oldest first. Staff only."""

    key: str = "list_canon_reviews"
    name: str = "Canon reviews"
    icon: str = "list"
    category: str = "staff"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.stories.services.canon_review import pending_canon_reviews  # noqa: PLC0415

        reviews = list(pending_canon_reviews())
        if not reviews:
            return ActionResult(success=True, message=NO_PENDING_REVIEWS)
        lines = ["Pending canon reviews:"]
        lines.extend(
            f"  [{review.pk}] {review.story.title} — tier {review.tier} (status {review.status})"
            for review in reviews
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ClearCanonReviewAction(Action):
    """Approve a pending canon review, with optional notes. Staff only."""

    key: str = "clear_canon_review"
    name: str = "Clear canon review"
    icon: str = "check"
    category: str = "staff"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "review": Record(REVIEW),
        "notes": Text(optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.stories.services.canon_review import clear_canon_review  # noqa: PLC0415

        review = kwargs["review"]
        if review.status != CanonReviewStatus.PENDING:
            return ActionResult(success=False, message=NOT_PENDING)
        updated = clear_canon_review(
            review, acting_account(actor, kwargs), notes=str(kwargs.get("notes") or "")
        )
        return ActionResult(
            success=True,
            message=f"Canon review #{updated.pk} cleared for {updated.story.title}.",
        )


@dataclass
class RequestCanonChangesAction(Action):
    """Send a pending canon review back with notes. Staff only."""

    key: str = "request_canon_changes"
    name: str = "Request canon changes"
    icon: str = "undo"
    category: str = "staff"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "review": Record(REVIEW),
        "notes": Text(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.stories.services.canon_review import request_changes  # noqa: PLC0415

        review = kwargs["review"]
        if review.status != CanonReviewStatus.PENDING:
            return ActionResult(success=False, message=NOT_PENDING)
        updated = request_changes(review, acting_account(actor, kwargs), notes=kwargs["notes"])
        return ActionResult(
            success=True,
            message=f"Canon review #{updated.pk} returned with changes for {updated.story.title}.",
        )
