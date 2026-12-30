"""Which fights decide something in a story, and how much it has already put at risk."""

from __future__ import annotations

from django.db.models import Sum

from world.societies.constants import RenownRisk
from world.stories.constants import BeatOutcome, ClimaxScope, StakeResolutionColumn
from world.stories.models import Beat, Stake


def climax_of(beat: Beat) -> ClimaxScope | None:
    """What ``beat`` decides: its episode, its chapter, the whole story, or nothing.

    A beat decides something when it is the last one open in its episode, something is at
    stake, and its GM has written what happens when each stake is lost. Until then the
    fight counts as an ordinary one.
    """
    episode = beat.episode
    if episode.beats.filter(outcome=BeatOutcome.UNSATISFIED).exclude(pk=beat.pk).exists():
        return None
    if beat.risk == RenownRisk.NONE or not _loss_is_written(beat):
        return None
    if episode.is_ending:
        return ClimaxScope.STORY
    if episode.chapter.episodes.filter(order__gt=episode.order).exists():
        return ClimaxScope.EPISODE
    return ClimaxScope.CHAPTER


def _loss_is_written(beat: Beat) -> bool:
    """Whether every stake of ``beat`` has a losing branch, each with its story written."""
    stake_ids = set(beat.stakes.values_list("pk", flat=True))
    losses = beat.stakes.filter(resolutions__column=StakeResolutionColumn.LOSS).values_list(
        "pk", "resolutions__narrative_summary"
    )
    written = {pk for pk, text in losses if text.strip()}
    blank = {pk for pk, text in losses if not text.strip()}
    return bool(stake_ids) and written == stake_ids and not blank


def severity_risked_before(beat: Beat) -> int:
    """The summed severity of the stakes this story has already played out."""
    played_out = Beat.objects.filter(
        episode__chapter__story_id=beat.episode.chapter.story_id,
        stake_activations__resolved_at__isnull=False,
    ).exclude(pk=beat.pk)
    return Stake.objects.filter(beat__in=played_out).aggregate(total=Sum("severity"))["total"] or 0
