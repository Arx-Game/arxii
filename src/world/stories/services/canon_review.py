"""Canon-impact review service layer (#2003).

All ``CanonReview`` lifecycle transitions live here. The readiness gate itself
is in :mod:`world.stories.services.stakes` (``validate_stakes_readiness``) —
this module answers "is this story cleared?" and mutates review rows.

Auto-downgrade, never hard-block: an unreviewed WORLD-tier story's staked beats
activate UNREADY (effective risk NONE); the scene still runs and nothing pays.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from world.stories.constants import CanonReviewStatus
from world.stories.models import Beat, CanonReview, Story

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.gm.models import GMProfile


def _notify_story_owners(story: Story, *, body: str) -> None:
    """Fan out a SYSTEM NarrativeMessage to each owning GM's notification sheet.

    Mirrors ``custody_clearance._notify_gm``: resolves each owner account's
    GM notification-target CharacterSheet via ``get_notification_target_for_gm``
    and skips gracefully when none is resolvable.
    """
    from world.gm.models import GMProfile  # noqa: PLC0415
    from world.gm.services import get_notification_target_for_gm  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    owner_ids = list(story.owners.values_list("pk", flat=True))
    gm_profiles = GMProfile.objects.filter(account_id__in=owner_ids)
    sheets = [
        sheet
        for sheet in (get_notification_target_for_gm(gm) for gm in gm_profiles)
        if sheet is not None
    ]
    if not sheets:
        return
    send_narrative_message(
        recipients=sheets,
        body=body,
        category=NarrativeCategory.SYSTEM,
        related_story=story,
    )


def latest_review_for_story(story: Story) -> CanonReview | None:
    """The most recent ``CanonReview`` for ``story`` (any status), or None."""
    return story.canon_reviews.order_by("-created_at").first()


def pending_canon_reviews() -> QuerySet[CanonReview]:
    """All PENDING canon reviews, oldest first (for the staff queue)."""
    return (
        CanonReview.objects.filter(status=CanonReviewStatus.PENDING)
        .select_related("story")
        .order_by("created_at")
    )


def story_is_cleared(story: Story) -> bool:
    """True iff ``story`` has at least one CLEARED review."""
    return story.canon_reviews.filter(status=CanonReviewStatus.CLEARED).exists()


def escalation_tier_for_story(story: Story) -> str:
    """The effective impact tier after the beat-level escalation heuristic (#2003).

    Authored data only (never parsed from prose). On a GROUP/GLOBAL story, any
    beat staking a society-level FACTION subject, or carrying EXTREME declared
    risk, escalates the effective tier to at least REGIONAL for review purposes.
    TABLE/CHARACTER-scope stories never escalate. The result is surfaced as a
    readiness problem (not a hard block) by callers — the author's
    ``impact_tier`` is unchanged on the model.

    Returns an ``ImpactTier`` value.
    """
    from world.societies.constants import (  # noqa: PLC0415
        ImpactTier,
        RenownRisk,
        canon_review_class,
        impact_tier_rank,
    )
    from world.stories.constants import StakeSubjectKind, StoryScope  # noqa: PLC0415

    if story.scope not in (StoryScope.GROUP, StoryScope.GLOBAL):
        return story.impact_tier
    if canon_review_class(story.impact_tier) == ImpactTier.WORLD:
        # Already the highest review class: no further escalation possible.
        return story.impact_tier

    story_beats = Beat.objects.filter(episode__chapter__story=story)
    escalates = story_beats.filter(
        stakes__subject_kind=StakeSubjectKind.FACTION,
        stakes__subject_society__isnull=False,
    ).exists()
    if not escalates:
        escalates = story_beats.filter(risk=RenownRisk.EXTREME).exists()

    if escalates and impact_tier_rank(story.impact_tier) < impact_tier_rank(ImpactTier.REGIONAL):
        return ImpactTier.REGIONAL
    return story.impact_tier


def regional_auto_clears(gm_profile: GMProfile) -> bool:
    """Whether ``gm_profile``'s level cap auto-clears REGIONAL impact tiers."""
    from world.gm.models import GMLevelCap  # noqa: PLC0415

    cap = GMLevelCap.objects.filter(level=gm_profile.level).first()
    return bool(cap and cap.auto_clear_regional)


def request_canon_review(story: Story, *, tier: str | None = None) -> CanonReview:
    """Create a PENDING ``CanonReview`` for ``story``.

    Idempotent: returns the existing pending review if one is already open
    (its ``tier`` is left as-is — a review already in flight keeps the tier
    it was opened at). ``tier`` defaults to ``story.impact_tier``;
    ``ensure_canon_review_for_story`` passes the escalated effective tier
    explicitly so a beat-driven escalation is recorded even when the
    author's own ``impact_tier`` hasn't been raised.
    """
    existing = story.canon_reviews.filter(status=CanonReviewStatus.PENDING).first()
    if existing is not None:
        return existing
    with transaction.atomic():
        review, _created = CanonReview.objects.get_or_create(
            story=story,
            status=CanonReviewStatus.PENDING,
            defaults={"tier": tier if tier is not None else story.impact_tier},
        )
    return review


def ensure_canon_review_for_story(story: Story, gm_profile: GMProfile | None) -> CanonReview | None:
    """Wire the impact-tier request loop end to end (#3304).

    The single orchestrator every seam that can raise a story's canon-review
    tier routes through: the web/telnet ``story impact`` setters and the
    beat-driven escalation heuristic (``escalation_tier_for_story``, called
    from ``stakes._canon_review_problems``) all call this instead of
    ``request_canon_review`` directly, so none of them can raise the
    effective tier without a review existing to show for it.

    Uses the *escalated* effective tier (``escalation_tier_for_story``), not
    the raw ``story.impact_tier`` — a GROUP/GLOBAL story that never had its
    authored tier raised but whose beats trigger the escalation heuristic
    still gets a review.

    - Effective tier TABLE: no review needed, returns None.
    - Effective tier REGIONAL: a review is requested; if ``gm_profile`` is
      not None and its level cap auto-clears REGIONAL
      (``regional_auto_clears``), the review is immediately system-cleared
      (``reviewer=None``, an auditable stamp rather than skipping the row).
    - Effective tier WORLD: always requested, never auto-cleared, no matter
      the GM's level cap.

    Idempotent — safe to call on every readiness check / impact-tier save.
    A repeat call short-circuits to the existing CLEARED review once one
    covers the required tier (at or above it), rather than minting a second
    row: ``request_canon_review``'s own dedup only matches a still-PENDING
    row, so without this a second call after an auto-clear (PENDING ->
    CLEARED, nothing PENDING left to match) would open and immediately
    auto-clear a brand new review every time it's called.
    """
    from world.societies.constants import ImpactTier, canon_review_class  # noqa: PLC0415

    tier_order = [ImpactTier.REGIONAL, ImpactTier.WORLD]
    # A review is requested at its class (Regional or World), whatever step the story is at.
    tier = canon_review_class(escalation_tier_for_story(story))
    if tier is None:
        return None

    cleared = (
        story.canon_reviews.filter(status=CanonReviewStatus.CLEARED).order_by("-created_at").first()
    )
    if cleared is not None and tier_order.index(cleared.tier) >= tier_order.index(tier):
        return cleared

    review = request_canon_review(story, tier=tier)
    if (
        review.status == CanonReviewStatus.PENDING
        and tier == ImpactTier.REGIONAL
        and gm_profile is not None
        and regional_auto_clears(gm_profile)
    ):
        review = clear_canon_review(review, reviewer=None, notes="auto-cleared by GM level cap")
    return review


def clear_canon_review(
    review: CanonReview,
    reviewer: AccountDB | None,
    *,
    notes: str = "",
) -> CanonReview:
    """Mark a PENDING review CLEARED and stamp the resolution.

    ``reviewer=None`` is the system auto-clear path
    (``ensure_canon_review_for_story``'s REGIONAL auto-clear branch, #3304).
    ``CanonReviewViewSet.clear`` always passes the authenticated staff
    account, so the API path can never produce a system-stamped row.
    """
    if review.status != CanonReviewStatus.PENDING:
        msg = (
            f"CanonReview {review.pk} is not PENDING (status={review.status!r}); "
            "only PENDING reviews can be cleared."
        )
        raise ValueError(msg)
    review.status = CanonReviewStatus.CLEARED
    review.reviewer = reviewer
    review.notes = notes
    review.resolved_at = timezone.now()
    review.save(update_fields=["status", "reviewer", "notes", "resolved_at"])
    _notify_story_owners(
        review.story,
        body=(
            f'Your story "{review.story.title}" has been cleared for canon '
            f"impact (tier {review.tier})."
        ),
    )
    return review


def request_changes(
    review: CanonReview,
    reviewer: AccountDB,
    *,
    notes: str,
) -> CanonReview:
    """Send a PENDING review back to the Lead GM with change-request notes."""
    if review.status != CanonReviewStatus.PENDING:
        msg = (
            f"CanonReview {review.pk} is not PENDING (status={review.status!r}); "
            "only PENDING reviews can be returned with changes requested."
        )
        raise ValueError(msg)
    review.status = CanonReviewStatus.CHANGES_REQUESTED
    review.reviewer = reviewer
    review.notes = notes
    review.resolved_at = timezone.now()
    review.save(update_fields=["status", "reviewer", "notes", "resolved_at"])
    _notify_story_owners(
        review.story,
        body=(
            f'Staff requested changes on your story "{review.story.title}"\'s '
            f"canon review (tier {review.tier}): {notes}"
        ),
    )
    return review
