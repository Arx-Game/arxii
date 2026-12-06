"""What a tagged check pays beyond the roll itself (#5381 rulings 50 to 53, call 93).

A tagged check is a roll its player said is about a goal, a like or a struggle
(``TaggedCheck``). The roll pays a reverie or costs a crashout when it settles
(``world.quirks.check_context``). The rewards here come later, and each is read by the
system that pays it:

- ``tagged_nomination_awards``: a character's second nomination award of the week, on a
  curve of its own, for the people who nominated interactions that carry a rolled tag.
  The weekly nomination settlement
  (``world.progression.services.nomination_processing``) reads it.
- ``process_weekly_tagged_development``: a card pays development to the skill a
  successful roll about a like or a struggle checked. It is paid in the weekly run, never
  at the roll (ruling 53), because nominations arrive after the role-play.
- ``tagged_resonance_bonus``: a card adds resonance when the act a tagged roll recorded
  is marked. The marking service (``world.magic.services.marking``) reads it.

Nothing here is shown to anyone but the roll's own player. A reader who nominates an
interaction learns nothing about its tag: these awards go to the writer alone, and nothing
is paid to, or changed for, the nominator.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from itertools import groupby
import logging
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Count, Q, QuerySet

from world.checks.constants import SUCCESS_TIER_MIN_LEVEL
from world.game_clock.week_services import get_previous_game_week
from world.mechanics.constants import (
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
    TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
    TAGGED_RESONANCE_CATEGORY_NAME,
    TAGGED_RESONANCE_GOAL_TARGET_NAME,
    TAGGED_RESONANCE_QUIRK_TARGET_NAME,
)
from world.mechanics.levers import lever_total, lever_totals
from world.progression.constants import NominationTargetType
from world.progression.models import Nomination
from world.progression.services.awards import award_development_points
from world.progression.services.nomination_processing import stepped_xp
from world.progression.services.skill_development import get_character_path_level
from world.progression.types import DevelopmentSource, ProgressionReason
from world.quirks.constants import (
    TAGGED_DEVELOPMENT_DESCRIPTION,
    TAGGED_DEVELOPMENT_SPECIALIZATION_DESCRIPTION,
    TAGGED_NOMINATION_DESCRIPTION,
    EntryKind,
    QuirkKind,
)
from world.quirks.models import QuirkConfig, TaggedCheck
from world.quirks.types import TaggedNominationAward
from world.secrets.constants import one_of_entries
from world.skills.services import develop_specialization, get_specialization_value
from world.traits.models import TraitType

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.game_clock.models import GameWeek
    from world.magic.models import RecordedAct
    from world.skills.models import Specialization
    from world.traits.models import Trait

logger = logging.getLogger("world.quirks.rewards")

#: Each quirk kind's development lever target (the names are the kinds' own values).
_DEVELOPMENT_LEVER_TARGET: dict[str, str] = {
    QuirkKind.STRUGGLE: TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
    QuirkKind.LIKE: TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
}


def _kinds_of(tagged_check: TaggedCheck) -> set[str]:
    """The kinds of entry (``EntryKind``) a tagged check is about: a goal, a like or a
    struggle, or a goal and one of the others."""
    kinds: set[str] = set()
    if tagged_check.goal_id is not None:
        kinds.add(EntryKind.GOAL)
    if tagged_check.quirk_id is not None:
        kinds.add(tagged_check.quirk.kind)
    return kinds


def tagged_nomination_awards(nominations: QuerySet[Nomination]) -> list[TaggedNominationAward]:
    """Each character's second nomination award of the week: the one for nominations of
    interactions whose roll was about a goal, a like or a struggle (ruling 50).

    ``nominations`` is the week's rows the nomination settlement is paying.

    The owner's correction of 2026-12-06: "What I meant was that a regular nomination (ie
    an old school vote) that for any interaction, vs one for a goal or a quirk, are
    separate xp awards, with different diminishing returns. Like if someone has had 50
    interactions nominated, that is on the far downward curve of xp. If then someone has
    another interaction with a struggle tagged, that's their 51st interaction nom, but
    first quirk/goal nom, so tiny + full".

    So a character has two nomination awards a week, each on its own curve. The regular
    one counts every nomination, of a tagged interaction or a plain one, and is not paid
    here. This one is counted the way the regular one is: the number of people who
    nominated the character this week, among the nominations of the character's
    interactions that carry a tagged check with a rolled result. It pays
    ``stepped_xp(people, QuirkConfig.tagged_check_first_xp)`` once. It is one curve for the
    character's week: a person who nominated three tagged interactions is one person, and
    an interaction about a goal and a struggle counts once. No weekly limit applies.

    Only a tag with a rolled result counts: a tag on a pose that rolled nothing earns
    nothing (call 95), and neither does a record that only says a reverie was spent. The
    award's line names the kinds of entry the counted rolls were about and never an entry.
    """
    cited = list(
        nominations.filter(target_type=NominationTargetType.INTERACTION).values_list(
            "nominee_id", "target_id", "nominator_id"
        )
    )
    if not cited:
        return []
    rolled = (
        TaggedCheck.objects.filter(
            interaction_id__in={interaction_id for _sheet_id, interaction_id, _account in cited},
            outcome__isnull=False,
        )
        .filter(Q(goal__isnull=False) | Q(quirk__isnull=False))
        .select_related("quirk")
    )
    # A tagged check counts for the character who rolled it, on the interaction it hangs on.
    kinds_by_piece: dict[tuple[int, int], set[str]] = defaultdict(set)
    for row in rolled:
        kinds_by_piece[(row.character_id, row.interaction_id)] |= _kinds_of(row)
    people_by_sheet: dict[int, set[int]] = defaultdict(set)
    kinds_by_sheet: dict[int, set[str]] = defaultdict(set)
    for sheet_id, interaction_id, account_id in cited:
        kinds = kinds_by_piece.get((sheet_id, interaction_id))
        if kinds:
            people_by_sheet[sheet_id].add(account_id)
            kinds_by_sheet[sheet_id] |= kinds
    first_xp = QuirkConfig.get_singleton().tagged_check_first_xp
    return [
        TaggedNominationAward(
            sheet_id=sheet_id,
            amount=stepped_xp(len(people), first_xp),
            description=TAGGED_NOMINATION_DESCRIPTION.format(
                entry=one_of_entries(
                    *(kind.names for kind in EntryKind if kind in kinds_by_sheet[sheet_id])
                )
            ),
        )
        for sheet_id, people in sorted(people_by_sheet.items())
    ]


# --- Development from a tagged check ------------------------------------------------------


def tagged_development_weekly_cap(sheet: CharacterSheet) -> int:
    """The most development the cards pay ``sheet`` in one game week (ruling 53).

    ``QuirkConfig.tagged_development_cap_per_level`` (100) times the character's level,
    for likes and struggles together. The level is the one development from a check
    already reads (``get_character_path_level``: the primary class level, and 1 for a
    character with none).
    """
    per_level = QuirkConfig.get_singleton().tagged_development_cap_per_level
    return per_level * get_character_path_level(sheet.character)


def developed_by_check(
    sheet: CharacterSheet, check_type: CheckType
) -> list[Trait | Specialization]:
    """The skills and specializations a roll of ``check_type`` by ``sheet`` checked.

    Read from what the check type is composed of, because a roll stores neither: each
    skill among its trait rows (never a stat: the card pays "a skill or specialization"),
    heaviest first, then each specialization among its rows that the character holds,
    since a specialization adds to a roll only for a character who holds it. A skill a
    roll added at call time (a cast's Path skill) is on no row and is not found.
    """
    skill_rows = sorted(
        (row for row in check_type.cached_trait_rows if row.trait.trait_type == TraitType.SKILL),
        key=lambda row: (-row.weight, row.trait.name, row.trait.pk),
    )
    held = sorted(
        (
            row.specialization
            for row in check_type.cached_specialization_rows
            if get_specialization_value(sheet.character, row.specialization) > 0
        ),
        key=lambda specialization: (specialization.name, specialization.pk),
    )
    return [*(row.trait for row in skill_rows), *held]


def _shares(points: int, count: int) -> list[int]:
    """``points`` shared as evenly as whole points allow among ``count``, the earlier
    ones taking the odd points. The shares always add up to ``points``."""
    base, odd = divmod(points, count)
    return [base + 1 if place < odd else base for place in range(count)]


def _pay_development(
    sheet: CharacterSheet, check_type: CheckType, quirk_kind: str, points: int
) -> int:
    """Pay ``points`` to what a roll of ``check_type`` checked; returns the points paid.

    The points are one interaction's, so they are shared among the skills and
    specializations the roll checked and never paid to each in full. A check type that
    names no skill pays nothing.
    """
    from world.skills.models import Specialization  # noqa: PLC0415

    recipients = developed_by_check(sheet, check_type)
    if not recipients:
        return 0
    entry = QuirkKind(quirk_kind).names.with_article
    paid = 0
    for recipient, share in zip(recipients, _shares(points, len(recipients)), strict=True):
        if share <= 0:
            continue
        if isinstance(recipient, Specialization):
            develop_specialization(
                sheet,
                recipient,
                share,
                description=TAGGED_DEVELOPMENT_SPECIALIZATION_DESCRIPTION.format(
                    entry=entry, name=recipient.name
                ),
                source=DevelopmentSource.TAGGED_CHECK,
            )
        else:
            award_development_points(
                sheet,
                recipient,
                DevelopmentSource.TAGGED_CHECK,
                share,
                reason=ProgressionReason.SYSTEM_AWARD,
                description=TAGGED_DEVELOPMENT_DESCRIPTION.format(entry=entry),
            )
        paid += share
    return paid


def _nominators_by_piece(
    game_week: GameWeek, tagged_checks: Iterable[TaggedCheck]
) -> dict[tuple[int, int], int]:
    """How many players nominated each tagged interaction in ``game_week``, by the
    writer's sheet id and the interaction's id. Settled nominations count: this runs after
    the nomination settlement has marked them."""
    interaction_ids = {
        row.interaction_id for row in tagged_checks if row.interaction_id is not None
    }
    if not interaction_ids:
        return {}
    counts = (
        Nomination.objects.filter(
            game_week=game_week,
            target_type=NominationTargetType.INTERACTION,
            target_id__in=interaction_ids,
        )
        .values("nominee", "target_id")
        .annotate(people=Count("nominator", distinct=True))
    )
    return {(count["nominee"], count["target_id"]): count["people"] for count in counts}


def _paying_kind(row: TaggedCheck) -> str | None:
    """The kind of the quirk a rolled success is about, or None when the row pays nothing."""
    if row.quirk_id is None or row.outcome is None or row.check_type is None:
        return None
    # The final result, after any lift: a Partial Success pays nothing (ruling 28).
    if row.outcome.success_level < SUCCESS_TIER_MIN_LEVEL:
        return None
    return row.quirk.kind


def _nominations_for_row(
    sheet: CharacterSheet,
    row: TaggedCheck,
    kind: str,
    seen: set[tuple[int, str]],
    nominators: Mapping[tuple[int, int], int],
) -> int | None:
    """The players who nominated the row's interaction, or None when that interaction has
    already paid this kind. A row with no interaction has no nominations."""
    if row.interaction_id is None:
        return 0
    # The card pays for the interaction, so one interaction pays a kind once.
    if (row.interaction_id, kind) in seen:
        return None
    seen.add((row.interaction_id, kind))
    return nominators.get((sheet.pk, row.interaction_id), 0)


def _pay_sheet_development(
    sheet: CharacterSheet,
    tagged_checks: list[TaggedCheck],
    nominators: Mapping[tuple[int, int], int],
) -> int:
    """Pay one character's week of successful rolls about a like or a struggle, oldest
    first, until the weekly cap is reached. Returns the development paid."""
    levers = lever_totals(
        sheet, TAGGED_DEVELOPMENT_CATEGORY_NAME, list(_DEVELOPMENT_LEVER_TARGET.values())
    )
    if not any(points > 0 for points in levers.values()):
        return 0
    room = tagged_development_weekly_cap(sheet)
    paid = 0
    seen: set[tuple[int, str]] = set()
    for row in tagged_checks:
        if room <= 0:
            break
        kind = _paying_kind(row)
        if kind is None:
            continue
        lever = levers[_DEVELOPMENT_LEVER_TARGET[kind]]
        if lever <= 0:
            continue
        people = _nominations_for_row(sheet, row, kind, seen, nominators)
        if people is None:
            continue
        points = _pay_development(sheet, row.check_type, kind, min(lever * (people + 1), room))
        room -= points
        paid += points
    return paid


@transaction.atomic
def process_weekly_tagged_development(game_week: GameWeek) -> int:
    """Pay the development the cards give for ``game_week``'s tagged rolls (ruling 53).

    The cards Real Winners Quit (a struggle) and its twin (a like): "The character gains
    development on a skill or specialization they successfully check ... Each interaction
    gives 20 times (its nominations plus 1), up to 100 times the character's level a
    week." The 20 is the character's ``tagged_development`` lever for the quirk's kind,
    so a character with no such card is paid nothing.

    For each of the week's rolls about a like or a struggle whose FINAL result is Success
    or better, the lever is paid once for the roll and once more for each player who
    nominated its interaction, so a roll nobody nominated pays the lever once. The points
    go to what the roll checked (``developed_by_check``), shared among them. One
    character is paid at most ``tagged_development_weekly_cap`` across both kinds; rolls
    are paid oldest first and the roll that reaches the cap is paid what is left.

    Every row of the week that has not been read is read here and marked
    (``TaggedCheck.development_settled``) in this transaction, whether or not it paid, so
    a second run finds none and pays nothing. A character's whole week is settled in one
    run, which is what lets the cap be counted here.

    Returns:
        The development points paid.
    """
    rows = list(
        TaggedCheck.objects.filter(game_week=game_week, development_settled=False)
        .select_related("character", "quirk", "outcome", "check_type")
        .order_by("character_id", "created_at", "pk")
    )
    if not rows:
        return 0
    nominators = _nominators_by_piece(game_week, rows)
    paid = 0
    for _sheet_id, sheet_rows in groupby(rows, key=lambda row: row.character_id):
        of_sheet = list(sheet_rows)
        paid += _pay_sheet_development(of_sheet[0].character, of_sheet, nominators)
    for row in rows:
        row.development_settled = True
    TaggedCheck.objects.bulk_update_with_reason(
        rows,
        ["development_settled"],
        batch_size=1000,
        reason="mark a week's tagged checks read for development in one write",
    )
    return paid


def weekly_tagged_development_task() -> None:
    """Cron wrapper: pay the cards' development for the week that just ended."""
    previous = get_previous_game_week()
    if previous is None:
        logger.info("No previous game week found; skipping development from tagged checks.")
        return
    paid = process_weekly_tagged_development(previous)
    logger.info("Paid %d development from tagged checks for %s", paid, previous)


# --- Resonance from a tagged check --------------------------------------------------------


def tagged_resonance_bonus(act: RecordedAct) -> int:
    """Resonance a card adds to what marking ``act`` pays, for what its roll was about.

    The cards Voracious ("When a check tagged with a quirk gives resonance, the character
    gains one more point") and Rapacious (the same for a goal; "Voracious and Rapacious
    can both apply to one check"). A roll gives resonance when its player marks the act
    the roll recorded, and the roll's ``TaggedCheck`` points at that act
    (``TaggedCheck.recorded_act``). When the roll was about a like or a struggle the
    character's ``tagged_resonance`` / ``quirk`` lever is added, and when it was about a
    goal the ``goal`` lever, each once however the act was tagged, and both for a roll
    about both. An act is marked once, so this is once for the interaction.

    0 for an act no tagged roll recorded, for a character with neither card, and for a
    roll in an ephemeral scene, which keeps no record. A lever never takes resonance away.
    """
    tags = list(
        TaggedCheck.objects.filter(
            recorded_act=act, character_id=act.character_sheet_id
        ).values_list("quirk_id", "goal_id")
    )
    if not tags:
        return 0
    sheet = act.character_sheet
    bonus = 0
    if any(quirk_id is not None for quirk_id, _goal_id in tags):
        bonus += lever_total(
            sheet, TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_QUIRK_TARGET_NAME
        )
    if any(goal_id is not None for _quirk_id, goal_id in tags):
        bonus += lever_total(
            sheet, TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_GOAL_TARGET_NAME
        )
    return max(0, bonus)
