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
from world.stories.permissions import user_leads_story
from world.stories.services.routing import beat_title
from world.stories.services.stakes import outcome_is_written, stakes_with_authored_branches
from world.stories.types import ClimaxReport

if TYPE_CHECKING:
    from collections.abc import Iterator

    from django.contrib.auth.base_user import AbstractBaseUser

    from world.stories.models import Story

_NO_BEAT = "No open story beat is settled by how this fight ends."
_ASK_THE_LEAD = "The story's Lead GM can see what is missing."
_NON_LETHAL = "This story is marked as non-lethal."
_NOT_SETTLED_BY_FIGHT = "The beat is not set to be settled by how its fight ends."


def climax_of(beat: Beat | None) -> ClimaxReport:
    """What ``beat`` decides: its episode, its chapter, the whole story, or nothing.

    A beat decides something when its fight's outcome settles it, it is the last one open in
    its episode, its story can kill (``has_real_stakes``), and its GM has written what
    happens when each stake is lost. Until then the fight counts as an ordinary one, and the
    report names what is missing.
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


def has_real_stakes(story: Story) -> bool:
    """Whether the worst can happen in ``story``: true unless its GM marked it non-lethal."""
    return not story.is_non_lethal


def is_fight_ahead(beat: Beat) -> bool:
    """Whether ``beat`` is a fight still to be settled."""
    return beat.kind == BeatKind.ENCOUNTER and beat.outcome == BeatOutcome.UNSATISFIED


def climax_shown_to(user: AbstractBaseUser | None, beat: Beat | None) -> ClimaxReport:
    """``climax_of`` as a GM who may run ``beat`` reads it.

    What is missing names the story's other beats, SECRET ones included. An assistant who is
    approved for this one beat learns only whether the fight decides anything.
    """
    report = climax_of(beat)
    if beat is None or not report.missing:
        return report
    if user is not None and (user.is_staff or user_leads_story(user, beat.episode.chapter.story)):
        return report
    return ClimaxReport(scope=None, missing=(_ASK_THE_LEAD,))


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
    stakes = stakes_with_authored_branches(beat)
    if not stakes:
        yield "The beat has no stakes."
    for stake in stakes:
        if not outcome_is_written(stake, StakeResolutionColumn.LOSS):
            yield f'The stake "{stake.player_summary}" has no loss written.'
    if not has_real_stakes(beat.episode.chapter.story):
        yield _NON_LETHAL


def severity_risked_before(beat: Beat) -> int:
    """The summed severity of the stakes this story has already played out."""
    played_out = Beat.objects.filter(
        episode__chapter__story_id=beat.episode.chapter.story_id,
        stake_activations__resolved_at__isnull=False,
    ).exclude(pk=beat.pk)
    return Stake.objects.filter(beat__in=played_out).aggregate(total=Sum("severity"))["total"] or 0
