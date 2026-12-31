"""Which fights decide something in a story, and how much it has already put at risk."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Sum

from world.societies.constants import RenownRisk
from world.stories.constants import (
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    ClimaxScope,
    StakeResolutionColumn,
)
from world.stories.models import Beat, Stake
from world.stories.services.routing import beat_title
from world.stories.types import ClimaxReport

if TYPE_CHECKING:
    from collections.abc import Iterator

_NO_BEAT = "No open story beat is settled by how this fight ends."
_NOT_SETTLED_BY_FIGHT = "The beat is not set to be settled by how its fight ends."


def climax_of(beat: Beat | None) -> ClimaxReport:
    """What ``beat`` decides: its episode, its chapter, the whole story, or nothing.

    A beat decides something when its fight's outcome settles it, it is the last one open in
    its episode, something is at stake, and its GM has written what happens when each stake is
    lost. Until then the fight counts as an ordinary one, and the report names what is missing.
    A fight that settles no beat (``beat_for_scene_conclusion`` found none) decides nothing.
    """
    if beat is None:
        return ClimaxReport(scope=None, missing=(_NO_BEAT,))
    missing = tuple(_missing_for_climax(beat))
    if missing:
        return ClimaxReport(scope=None, missing=missing)
    episode = beat.episode
    if episode.is_ending:
        return ClimaxReport(scope=ClimaxScope.STORY)
    if episode.chapter.episodes.filter(order__gt=episode.order).exists():
        return ClimaxReport(scope=ClimaxScope.EPISODE)
    return ClimaxReport(scope=ClimaxScope.CHAPTER)


def climax_ahead(beat: Beat) -> ClimaxReport | None:
    """``climax_of`` a beat that is a fight still to be settled; None for any other beat."""
    if beat.kind != BeatKind.ENCOUNTER or beat.outcome != BeatOutcome.UNSATISFIED:
        return None
    return climax_of(beat)


def climax_line(report: ClimaxReport) -> str:
    """The report as one line of text for a GM."""
    if report.scope is not None:
        return f"This fight decides the {report.scope.label.lower()}."
    return " ".join(["This counts as an ordinary fight.", *report.missing])


def _missing_for_climax(beat: Beat) -> Iterator[str]:
    """Each thing that keeps ``beat`` from deciding anything, as a sentence for its GM."""
    if beat.predicate_type != BeatPredicateType.OUTCOME_TIER:
        yield _NOT_SETTLED_BY_FIGHT
    still_open = beat.episode.beats.filter(outcome=BeatOutcome.UNSATISFIED).exclude(pk=beat.pk)
    for other in still_open:
        yield f'Beat #{other.pk} ("{beat_title(other)}") is still open in this episode.'
    if beat.risk == RenownRisk.NONE:
        yield "The beat has no risk set."
    stakes = list(beat.stakes.all())
    if not stakes:
        yield "The beat has no stakes."
    for stake in stakes:
        losses = [
            branch
            for branch in stake.prefetched_resolutions
            if branch.column == StakeResolutionColumn.LOSS
        ]
        if not losses or not all(branch.narrative_summary.strip() for branch in losses):
            yield f'The stake "{stake.player_summary}" has no loss written.'


def severity_risked_before(beat: Beat) -> int:
    """The summed severity of the stakes this story has already played out."""
    played_out = Beat.objects.filter(
        episode__chapter__story_id=beat.episode.chapter.story_id,
        stake_activations__resolved_at__isnull=False,
    ).exclude(pk=beat.pk)
    return Stake.objects.filter(beat__in=played_out).aggregate(total=Sum("severity"))["total"] or 0
