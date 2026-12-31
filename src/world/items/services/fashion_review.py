"""The yearly Fashion Review (#6166).

Nominations open on the first day of the eleventh month and votes on the first day of the
twelfth. Both close on New Year's Day, when the votes are counted once. The numbers are in
``world.items.constants`` and their reasons are on issue #6158.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from world.checks.models import CheckType
from world.checks.services import difficulty_points, perform_check_with_modifiers
from world.currency.constants import COPPERS_PER_GOLD, format_coppers
from world.currency.services import (
    get_or_create_purse,
    get_or_create_treasury,
    lock_holders,
    require_funds,
    transfer,
)
from world.game_clock.services import format_ic_month_opening, get_ic_now
from world.items.constants import (
    FASHION_REVIEW_ACCLAIM_BY_TIER,
    FASHION_REVIEW_CHECK_TYPE_NAME,
    FASHION_REVIEW_DONATION_STEP_GOLD,
    FASHION_REVIEW_FEE_GOLD,
    FASHION_REVIEW_FIRST_PLACE_AWARD,
    FASHION_REVIEW_MAX_DONATION_BONUS,
    FASHION_REVIEW_NOMINATION_MONTH,
    FASHION_REVIEW_PLACE_AWARD,
    FASHION_REVIEW_PLACES,
    FASHION_REVIEW_TARGET_LEVEL_BY_STANDING,
    FASHION_REVIEW_VOTING_MONTH,
)
from world.items.exceptions import FashionReviewError
from world.items.models import Outfit
from world.items.review_models import (
    FashionNomination,
    FashionReview,
    FashionReviewSettings,
    FashionVote,
)
from world.items.services.outfit_acclaim import grant_outfit_acclaim
from world.magic.services.gain import player_of_sheet
from world.scenes.services import active_persona_for_sheet
from world.societies.ranking_services import standing_steps

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.character_sheets.models import CharacterSheet

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReviewCalendar:
    """What the game's calendar says of the Review today."""

    year: int
    nominations_open: bool
    voting_open: bool

    @property
    def summary(self) -> str:
        """What is open today and the date of the next change, as players read it."""
        if self.voting_open:
            closes = format_ic_month_opening(1, self.year + 1)
            return f"Voting is open. The acclaimed outfits are listed on the {closes}."
        if self.nominations_open:
            opens = format_ic_month_opening(FASHION_REVIEW_VOTING_MONTH, self.year)
            return f"Nominations are open. Voting opens on the {opens}."
        opens = format_ic_month_opening(FASHION_REVIEW_NOMINATION_MONTH, self.year)
        return f"Nominations open on the {opens}."


def review_calendar() -> ReviewCalendar | None:
    """Where the Review stands on the game's calendar, or None with no game clock."""
    now = get_ic_now()
    if now is None:
        return None
    return ReviewCalendar(
        year=now.year,
        nominations_open=now.month >= FASHION_REVIEW_NOMINATION_MONTH,
        voting_open=now.month >= FASHION_REVIEW_VOTING_MONTH,
    )


def last_review() -> FashionReview | None:
    """The latest Review whose votes are counted."""
    return FashionReview.objects.filter(tallied_at__isnull=False).order_by("-ic_year").first()


def is_at_review(sheet: CharacterSheet) -> bool:
    """Whether the character stands in the room where the Review is held."""
    settings = FashionReviewSettings.objects.cached_singleton()
    here = sheet.character.location
    return settings is not None and here is not None and here.pk == settings.room_id


def outfits_to_nominate(sheet: CharacterSheet) -> list[Outfit]:
    """The character's outfits that gained acclaim since the last Review and are not in this one."""
    calendar = review_calendar()
    if calendar is None or not calendar.nominations_open:
        return []
    last = last_review()
    outfits = Outfit.objects.filter(character_sheet=sheet).exclude(
        nominations__review__ic_year=calendar.year
    )
    if last is None:
        return list(outfits.filter(acclaim__gt=0))
    return list(outfits.filter(acclaim_gained_at__gt=last.tallied_at))


def open_nominations() -> QuerySet[FashionNomination]:
    """What is up for the vote this year, by name."""
    calendar = review_calendar()
    year = calendar.year if calendar is not None and calendar.nominations_open else None
    return (
        FashionNomination.objects.filter(review__ic_year=year, review__tallied_at=None)
        .select_related("outfit", "persona")
        .order_by("outfit__name", "pk")
    )


def _locked_review(sheet: CharacterSheet, *, voting: bool) -> FashionReview:
    """This year's Review, held until the transaction ends so that nobody pays twice.

    Raises:
        FashionReviewError: The character is not at the Whisper House, or it is too early.
    """
    if not is_at_review(sheet):
        msg = "You can only do that at the Whisper House."
        raise FashionReviewError(msg)
    calendar = review_calendar()
    if calendar is None or not calendar.nominations_open:
        msg = "Nominations for the Fashion Review are not open."
        raise FashionReviewError(msg)
    if voting and not calendar.voting_open:
        msg = "Voting in the Fashion Review is not open yet."
        raise FashionReviewError(msg)
    review, _ = FashionReview.objects.get_or_create(ic_year=calendar.year)
    locked = FashionReview.objects.select_for_update().filter(pk=review.pk, tallied_at=None)
    if not locked.values_list("pk"):
        msg = "The votes of this Fashion Review are already counted."
        raise FashionReviewError(msg)
    return review


def _require_gold(sheet: CharacterSheet, *, donation: int = 0) -> None:
    """Refuse, before anything is rolled, a character who cannot pay the whole sum."""
    total = FASHION_REVIEW_FEE_GOLD * COPPERS_PER_GOLD + donation
    try:
        require_funds(get_or_create_purse(sheet), total)
    except ValidationError as exc:
        msg = f"You need {format_coppers(total)} for that."
        raise FashionReviewError(msg) from exc


def _pay(sheet: CharacterSheet, *, reason: str, donation: int = 0) -> None:
    """Take the fee, which leaves the game, and the donation, which goes to the house.

    The last step of what is paid for: a rollback does not restore the purse in memory, so
    nothing that can fail may come after it.
    """
    purse = get_or_create_purse(sheet)
    settings = FashionReviewSettings.objects.cached_singleton()
    house = settings.organization if settings is not None else None
    treasury = get_or_create_treasury(house) if donation and house is not None else None
    if treasury is not None:
        lock_holders(purse, treasury)
    _require_gold(sheet, donation=donation)
    fee = FASHION_REVIEW_FEE_GOLD * COPPERS_PER_GOLD
    transfer(amount=fee, reason=reason, from_purse=purse)
    if donation:
        transfer(
            amount=donation,
            reason="A donation to the Whisper House",
            from_purse=purse,
            to_treasury=treasury,
        )


@transaction.atomic
def nominate_outfit(sheet: CharacterSheet, outfit: Outfit) -> FashionNomination:
    """Put the character's own outfit up for this year's vote, for the fee.

    Raises:
        FashionReviewError: With the reason the player reads.
    """
    review = _locked_review(sheet, voting=False)
    if FashionNomination.objects.filter(review=review, outfit=outfit).exists():
        msg = "That outfit is already nominated."
        raise FashionReviewError(msg)
    if outfit not in outfits_to_nominate(sheet):
        msg = "That outfit has gained no acclaim since the last Fashion Review."
        raise FashionReviewError(msg)
    _require_gold(sheet)
    nomination = FashionNomination.objects.create(
        review=review, outfit=outfit, persona=active_persona_for_sheet(sheet)
    )
    _pay(sheet, reason=f"Nominated {outfit.name} for the Fashion Review")
    return nomination


@transaction.atomic
def cast_vote(
    sheet: CharacterSheet, nomination: FashionNomination, *, donation: int = 0
) -> FashionVote:
    """Leave the character's one written vote of the year, and roll for what it is worth.

    ``donation`` is in coppers. The voter's standing makes the target easier, and lifts a
    result that succeeded by as many tiers.

    Raises:
        FashionReviewError: With the reason the player reads.
    """
    review = _locked_review(sheet, voting=True)
    if nomination.review_id != review.pk:
        msg = "That outfit is not in this Fashion Review."
        raise FashionReviewError(msg)
    if FashionVote.objects.filter(review=review, voter=sheet).exists():
        msg = "You have already voted in this Fashion Review."
        raise FashionReviewError(msg)
    owner = nomination.outfit.character_sheet
    player = player_of_sheet(sheet)
    if owner == sheet or (player is not None and player == player_of_sheet(owner)):
        msg = "You cannot vote for an outfit of your own."
        raise FashionReviewError(msg)
    check_type = CheckType.objects.get(name=FASHION_REVIEW_CHECK_TYPE_NAME)
    standing = standing_steps(active_persona_for_sheet(sheet))
    bonus = donation // (FASHION_REVIEW_DONATION_STEP_GOLD * COPPERS_PER_GOLD)

    _require_gold(sheet, donation=donation)
    result = perform_check_with_modifiers(
        sheet.character,
        check_type,
        target_difficulty=difficulty_points(FASHION_REVIEW_TARGET_LEVEL_BY_STANDING[standing]),
        extra_modifiers=min(bonus, FASHION_REVIEW_MAX_DONATION_BONUS),
        skip_fashion=True,
    )
    vote = FashionVote.objects.create(
        review=review,
        nomination=nomination,
        voter=sheet,
        acclaim=acclaim_for_vote(result.success_level, standing),
    )
    _pay(sheet, reason="A vote in the Fashion Review", donation=donation)
    return vote


def acclaim_for_vote(success_level: int, standing: int) -> int:
    """What a vote gives: nothing on a failure, else the acclaim of the tier standing lifts it to.

    The top tier is as high as a vote goes.
    """
    if success_level <= 0:
        return 0
    top = len(FASHION_REVIEW_ACCLAIM_BY_TIER)
    return FASHION_REVIEW_ACCLAIM_BY_TIER[min(success_level + standing, top) - 1]


def place_awards(gained: dict[int, int]) -> dict[int, int]:
    """The extra acclaim for the best placed, by nomination. Equals share the better place.

    ``gained`` is what the votes gave each nomination. One that gained nothing has no place.
    """
    scores = sorted((score for score in gained.values() if score > 0), reverse=True)
    awards = {}
    for pk, score in gained.items():
        if score <= 0:
            continue
        place = scores.index(score) + 1
        if place == 1:
            awards[pk] = FASHION_REVIEW_FIRST_PLACE_AWARD
        elif place <= FASHION_REVIEW_PLACES:
            awards[pk] = FASHION_REVIEW_PLACE_AWARD
    return awards


def tally_finished_reviews() -> None:
    """Count the votes of every Review whose year is over."""
    calendar = review_calendar()
    if calendar is None:
        return
    waiting = FashionReview.objects.filter(tallied_at=None, ic_year__lt=calendar.year)
    for review in waiting.order_by("ic_year"):
        _tally(review)


@transaction.atomic
def _tally(review: FashionReview) -> None:
    """Give the outfits what they gained, unless the votes were counted already."""
    locked = FashionReview.objects.select_for_update().filter(pk=review.pk, tallied_at=None)
    if not locked.values_list("pk"):
        return
    nominations = list(review.nominations.select_related("outfit__character_sheet"))
    votes = review.votes.values("nomination").annotate(total=Sum("acclaim"))
    gained = {row["nomination"]: row["total"] for row in votes}
    awards = place_awards(gained)
    for nomination in nominations:
        total = gained.get(nomination.pk, 0) + awards.get(nomination.pk, 0)
        if total:
            nomination.acclaim_gained = total
            nomination.save(update_fields=["acclaim_gained"])
            grant_outfit_acclaim(nomination.outfit, total, qualifies_for_review=False)
    review.tallied_at = timezone.now()
    review.save(update_fields=["tallied_at"])
    logger.info("Fashion Review of %d: counted %d nomination(s)", review.ic_year, len(nominations))


def acclaimed_outfits(review: FashionReview) -> list[FashionNomination]:
    """The public list of a counted Review: what gained acclaim, the most first."""
    return list(
        review.nominations.filter(acclaim_gained__gt=0)
        .select_related("outfit", "persona")
        .order_by("-acclaim_gained", "outfit__name", "pk")
    )
