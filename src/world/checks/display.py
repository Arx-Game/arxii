"""The check card: what a screen shows about a check before the roll.

``describe_check`` answers one question for every surface: given a character, a check
type, a difficulty and the consequences that can follow, what is the difficulty word, the
gap, the chance of each success level, each result's outcomes and the modifier lines.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Protocol

from django.core.exceptions import ObjectDoesNotExist

from world.checks.constants import (
    EffectType,
    ModifierDirection,
    ModifierSize,
    ModifierSourceKind,
)
from world.checks.models import ConsequenceEffect
from world.checks.modifier_values import ValueTable, load_taper_rules, load_value_table
from world.checks.services import (
    _compute_check_breakdown,
    collect_check_modifiers,
    equipped_item_check_modifiers,
)
from world.checks.slide import load_ranks, resolve_standing
from world.checks.types import ModifierBreakdown
from world.progression.services.skill_development import get_character_path_level
from world.traits.models import ResultChart

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.models import ConsequencePool
    from actions.types import PlayerAction, WeightedConsequence
    from world.checks.models import CheckType
    from world.checks.outcome_models import ConsequenceOutcomeModifier
    from world.checks.slide import SlidBand
    from world.checks.types import CheckStanding, ExtraTraitTerm, ModifierContribution
    from world.conditions.models import ConditionInstance
    from world.covenants.perks.context import SituationContext
    from world.scenes.models import Scene
    from world.skills.models import Specialization


class HasSourceKind(Protocol):
    """A modifier row that names its source kind."""

    source_kind: str


STAFF_ONLY_SOURCE_KINDS = frozenset({ModifierSourceKind.ROLLMOD})
ROLLER_ONLY_SOURCE_KINDS = frozenset({ModifierSourceKind.BOTCH_IMMUNITY})


@dataclass(frozen=True)
class CardOutcome:
    """One outcome inside a result: its label (None while hidden) and its share."""

    label: str | None
    hidden: bool
    can_kill: bool
    weight_percent: int  # share inside its success level, whole percent


@dataclass(frozen=True)
class CardResult:
    """One success level of the card: its name, its chance and its outcomes."""

    success_level: int
    name: str  # CheckOutcome.name
    chance_percent: int | None  # None when no chart was found
    can_kill: bool
    outcomes: list[CardOutcome]


@dataclass(frozen=True)
class ModifierLine:
    """One modifier as a size word and a direction."""

    label: str
    size: str  # ModifierSize label, "" for a note or a modifier the table cannot size
    direction: str  # ModifierDirection value


@dataclass(frozen=True)
class CheckCard:
    """Everything a screen shows about a check before it is rolled."""

    check_name: str
    difficulty_word: str | None  # None for a contest or when no chart was found
    rank_gap: int | None  # None exactly when difficulty_word is None
    can_kill: bool
    results: list[CardResult]  # best success level first
    modifiers: list[ModifierLine]


def visible_modifier_rows[T: HasSourceKind](
    rows: Sequence[T], *, is_staff: bool, is_roller: bool
) -> list[T]:
    """
    One visibility rule for modifier rows, used by the stored outcome's serializer and the
    check card.
    """
    if is_staff:
        return list(rows)
    hidden = STAFF_ONLY_SOURCE_KINDS
    if not is_roller:
        hidden = hidden | ROLLER_ONLY_SOURCE_KINDS
    return [row for row in rows if row.source_kind not in hidden]


def modifier_size(
    value: int, own_size: int | None, roller_level: int, table: ValueTable
) -> ModifierSize | None:
    """The size word of a modifier worth ``value`` points, or None when it has no word.

    A modifier with its own size reads as that size. Otherwise each size's worth at the
    roller's level (at least 1) is read from ``table`` and the nearest worth to the
    modifier's magnitude wins, the smaller size on a tie. A magnitude above the largest
    worth reads as the largest size. None for a modifier that counted for nothing, and
    None when the table gives no size a worth, so the row shows its label alone.
    """
    if value == 0:
        return None
    if own_size is not None:
        return ModifierSize(own_size)
    level = max(roller_level, 1)
    worths: dict[ModifierSize, int] = {}
    for size in ModifierSize:
        worth = table.value(level, size.value)
        if worth is not None:
            worths[size] = worth
    if not worths:
        return None
    magnitude = abs(value)
    return min(worths, key=lambda size: (abs(worths[size] - magnitude), size.value))


def modifier_lines(
    rows: Sequence[ModifierContribution | ConsequenceOutcomeModifier],
    *,
    roller_level: int,
    table: ValueTable | None = None,
) -> list[ModifierLine]:
    """``rows`` as size words with a direction; a row that counted for nothing is left off.

    ``rows`` carry the value each counted for (``ModifierBreakdown.counted_values``); a
    stored row already does. A "Cannot botch" row is kept as a note with no size, and a row
    the value table cannot size keeps its direction with an empty size word.
    """
    if not rows:
        return []
    table = load_value_table() if table is None else table
    lines: list[ModifierLine] = []
    for row in rows:
        size = modifier_size(row.value, row.size, roller_level, table)
        if row.value != 0:
            direction = ModifierDirection.BONUS if row.value > 0 else ModifierDirection.PENALTY
            word = "" if size is None else size.label
            lines.append(ModifierLine(label=row.source_label, size=word, direction=direction.value))
        elif row.source_kind == ModifierSourceKind.BOTCH_IMMUNITY:
            lines.append(
                ModifierLine(
                    label=row.source_label, size="", direction=ModifierDirection.NOTE.value
                )
            )
    return lines


def pool_rows(pool: ConsequencePool | None) -> list[WeightedConsequence]:
    """The weighted consequences of ``pool``, with inheritance resolved; none for no pool."""
    if pool is None:
        return []
    from actions.services import get_effective_consequences  # noqa: PLC0415

    return get_effective_consequences(pool)


_PERCENT = 100
# A share below this counts as no chance at all (float noise from the slide).
_NO_CHANCE = 1e-9


def whole_percents(weights: Sequence[float]) -> list[int]:
    """``weights`` as whole percents of their total, by largest remainder, summing to 100.

    A weight with any share shows at least 1; each point that takes is taken from the
    largest share. All zeros when the weights have no total.
    """
    total = sum(weights)
    if total <= 0:
        return [0] * len(weights)
    exact = [weight * _PERCENT / total for weight in weights]
    percents = [int(share) for share in exact]
    order = sorted(range(len(exact)), key=lambda i: (-(exact[i] - percents[i]), i))
    for index in order[: _PERCENT - sum(percents)]:
        percents[index] += 1
    for index, share in enumerate(exact):
        if share > _NO_CHANCE and percents[index] == 0:
            largest = max(range(len(percents)), key=lambda i: (percents[i], -i))
            if percents[largest] > 1:
                percents[largest] -= 1
                percents[index] = 1
    return percents


def chance_percents(bands: Sequence[SlidBand]) -> dict[int, int]:
    """Each band's chance as a whole percent by success level; the percents sum to 100."""
    percents = whole_percents([band.high - band.low for band in bands])
    return {
        int(band.outcome.success_level): percent
        for band, percent in zip(bands, percents, strict=True)
    }


def difficulty_word(rank_gap: int) -> str | None:
    """The name of the result chart read at ``rank_gap``, or None when no chart exists."""
    chart = ResultChart.get_chart_for_difference(rank_gap)
    return str(chart.name) if chart is not None else None


def hidden_consequence_ids(rows: Sequence[WeightedConsequence]) -> frozenset[int]:
    """The ids of ``rows`` with an effect that carries a condition nobody has discovered yet.

    Any effect counts, whatever its type, because several types (applying a condition,
    intoxicating) carry a ``condition_template``. A condition is undiscovered while the
    achievement that discovers it has no ``Discovery`` row and no character holds it:
    ``grant_achievement`` makes the first holder the discoverer, so an achievement with a
    holder is not a secret. One query. No query when no row is saved.
    """
    ids = [row.pk for row in rows if row.pk is not None]
    if not ids:
        return frozenset()
    return frozenset(
        ConsequenceEffect.objects.filter(
            consequence_id__in=ids,
            condition_template__discovery_achievement__isnull=False,
            condition_template__discovery_achievement__discovery__isnull=True,
            condition_template__discovery_achievement__character_achievements__isnull=True,
        ).values_list("consequence_id", flat=True)
    )


def killing_consequence_ids(
    character: ObjectDB, rows: Sequence[WeightedConsequence], *, has_target: bool = False
) -> frozenset[int]:
    """The ids of the ``rows`` that could kill ``character``, the roller (#5664).

    A row ticked "Can kill" with no damage effect of its own (it deals a lethal hit), and a
    row whose own damage on the roller would take them below 0 health after protection.
    ``has_target`` is whether the check has a target apart from the roller; without one,
    damage aimed at a target lands on the roller (``lands_on_roller``). One
    read for all rows; none when no row is saved. It reads the roller's health, so only the
    roller's own card and confirmation use it, never a wheel others watch.
    """
    from world.mechanics.effect_handlers import (  # noqa: PLC0415
        damage_after_protection,
        lands_on_roller,
    )

    ticked = {row.pk: bool(row.character_loss) for row in rows if row.pk is not None}
    if not ticked:
        return frozenset()
    effects = ConsequenceEffect.objects.filter(
        consequence_id__in=list(ticked), effect_type=EffectType.DEAL_DAMAGE
    ).select_related("damage_type")
    damaging: set[int] = set()
    on_roller: dict[int, list[ConsequenceEffect]] = {}
    for effect in effects:
        damaging.add(effect.consequence_id)
        if effect.damage_amount and lands_on_roller(effect.target, has_target=has_target):
            on_roller.setdefault(effect.consequence_id, []).append(effect)
    killing = {pk for pk, is_ticked in ticked.items() if is_ticked and pk not in damaging}
    try:
        health = character.sheet_data.vitals.health
    except (AttributeError, ObjectDoesNotExist):
        return frozenset(killing)
    # The same hit on the roller comes to the same damage, so it is worked out once per call.
    reduced: dict[tuple[int, int | None], int] = {}
    for pk, own in on_roller.items():
        total = 0
        for effect in own:
            hit = (effect.damage_amount, effect.damage_type_id)
            if hit not in reduced:
                reduced[hit] = damage_after_protection(
                    character, effect.damage_amount, effect.damage_type
                )
            total += reduced[hit]
        if total > max(health, 0):
            killing.add(pk)
    return frozenset(killing)


def _card_outcomes(
    rows: Sequence[WeightedConsequence],
    hidden_ids: frozenset[int],
    killing_ids: frozenset[int],
) -> list[CardOutcome]:
    """``rows`` as card outcomes, a hidden one carrying no label."""
    shares = whole_percents([row.weight for row in rows])
    outcomes: list[CardOutcome] = []
    for row, share in zip(rows, shares, strict=True):
        hidden = row.pk in hidden_ids
        outcomes.append(
            CardOutcome(
                label=None if hidden else row.label,
                hidden=hidden,
                can_kill=row.pk in killing_ids,
                weight_percent=share,
            )
        )
    return outcomes


def _card_results(
    bands: Sequence[SlidBand],
    rows: Sequence[WeightedConsequence],
    hidden_ids: frozenset[int] | None,
    killing_ids: frozenset[int],
    earlier_rows: Sequence[WeightedConsequence] = (),
) -> list[CardResult]:
    """The union of the chart's bands and the rows' success levels, best level first.

    ``hidden_ids`` is ``hidden_consequence_ids`` of ``rows`` (or of a superset of them) when
    the caller already has it; without it the ids are read here. ``killing_ids`` is
    ``killing_consequence_ids`` of the roller over ``rows`` and ``earlier_rows``.
    ``earlier_rows`` mark the
    levels at which a roll made before this one can kill (see ``describe_check``).
    """
    chances = chance_percents(bands)
    names: dict[int, str] = {int(band.outcome.success_level): band.outcome.name for band in bands}
    by_level: dict[int, list[WeightedConsequence]] = {}
    for row in rows:
        level = int(row.outcome_tier.success_level)
        names.setdefault(level, row.outcome_tier.name)
        by_level.setdefault(level, []).append(row)
    own_levels = set(names)
    earlier_kills: set[int] = set()
    for row in earlier_rows:
        if row.pk in killing_ids:
            level = int(row.outcome_tier.success_level)
            names.setdefault(level, row.outcome_tier.name)
            earlier_kills.add(level)
    if hidden_ids is None:
        hidden_ids = hidden_consequence_ids(rows)
    results: list[CardResult] = []
    for level in sorted(names, reverse=True):
        outcomes = _card_outcomes(by_level.get(level, []), hidden_ids, killing_ids)
        results.append(
            CardResult(
                success_level=level,
                name=str(names[level]),
                chance_percent=chances.get(level, 0) if bands and level in own_levels else None,
                can_kill=level in earlier_kills or any(outcome.can_kill for outcome in outcomes),
                outcomes=outcomes,
            )
        )
    return results


def describe_check(  # noqa: PLR0913 - the inputs a roll takes, so a card matches its roll
    character: ObjectDB,
    check_type: CheckType,
    target_difficulty: int | None,
    consequences: Sequence[WeightedConsequence] = (),
    *,
    extra_modifiers: int = 0,
    effort_level: str | None = None,
    fatigue_penalty: int = 0,
    specialization: Specialization | None = None,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    scene: Scene | None = None,
    extra_contributions: list[ModifierContribution] | None = None,
    skip_fashion: bool = False,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    situation_ctx: SituationContext | None = None,
    breakdown: ModifierBreakdown | None = None,
    viewer_is_staff: bool = False,
    value_table: ValueTable | None = None,
    hidden_ids: frozenset[int] | None = None,
    killing_ids: frozenset[int] | None = None,
    has_target: bool = False,
    earlier_rows: Sequence[WeightedConsequence] = (),
    active_conditions: Sequence[ConditionInstance] | None = None,
) -> CheckCard:
    """The card for a check before it is rolled.

    ``target_difficulty`` of None is a contest: no word, no gap and no chances. The card is
    read from the same inputs the roll takes and the same modifier seam. ``breakdown`` is
    the caller's own gathered modifiers; without one they are gathered here. A character
    with no sheet carries only ``extra_contributions``. Nothing is rolled, spent or
    announced. A ``breakdown`` is the whole of the caller's modifiers, so passing one with
    ``scene``, ``extra_contributions``, ``skip_fashion`` or ``active_conditions`` (which only
    shape a gathered one) is a programming error and raises ``ValueError``.
    ``situation_ctx`` is the context the roll passes: the card counts the situational perk
    points the roll counts, and announces none of them.

    A caller building several cards loads the shared lookups once and passes them:
    ``value_table`` is ``load_value_table()`` (what each size is worth, read for the modifier
    lines), ``hidden_ids`` is ``hidden_consequence_ids`` over every card's consequence
    rows and ``killing_ids`` is ``killing_consequence_ids`` of ``character`` over them. Each is
    read here when not given; ``has_target`` says whether the check has a target apart from
    ``character``, for that read. A card shown to someone other than the roller passes the ticked
    rows as ``killing_ids``, so it says nothing about the roller's health.

    ``earlier_rows`` are the consequences of rolls made before this one in the same action
    (a gated template's gates). The card lists none of their outcomes; a level at which one
    of them can kill is marked as able to kill, with no chance when only they reach it.
    """
    (card,) = describe_checks(
        character,
        check_type,
        (target_difficulty,),
        consequences,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
        fatigue_penalty=fatigue_penalty,
        specialization=specialization,
        level_override=level_override,
        stat_override=stat_override,
        scene=scene,
        extra_contributions=extra_contributions,
        skip_fashion=skip_fashion,
        extra_traits=extra_traits,
        situation_ctx=situation_ctx,
        breakdown=breakdown,
        viewer_is_staff=viewer_is_staff,
        value_table=value_table,
        hidden_ids=hidden_ids,
        killing_ids=killing_ids,
        has_target=has_target,
        earlier_rows=earlier_rows,
        active_conditions=active_conditions,
    )
    return card


def attach_template_cards(character: ObjectDB, actions: Sequence[PlayerAction]) -> None:
    """Fill ``check_card`` on each listed social action that carries an action template.

    The card is the template's check with the outcomes of its consequence pool (and its
    gates'), with no difficulty: what the target will do is not known before the action is
    sent, so the card shows no word and no chances. An action that already has a card, or
    that is not a social action backed by a template with a check, is left alone. The cost
    does not grow with the number of cards: the value table, the hidden-outcome read, the
    "Can kill" read, the taper rules, the character's active conditions (the
    ``character.conditions`` handler's list) and the worn items' modifiers on every card's
    check type (one read) are each loaded once and handed to each card's modifier gathering.
    """
    from actions.constants import ActionCategory, ActionTargetType  # noqa: PLC0415
    from actions.services import gate_consequences  # noqa: PLC0415
    from actions.types import ActionBackend  # noqa: PLC0415

    carded = [
        action
        for action in actions
        if action.check_card is None
        and action.backend == ActionBackend.REGISTRY
        and action.action_template is not None
        and action.action_template.category == ActionCategory.SOCIAL
        and action.action_template.check_type_id is not None
    ]
    if not carded:
        return
    rows = {
        action.action_template.pk: pool_rows(action.action_template.consequence_pool)
        for action in carded
    }
    hidden_ids = hidden_consequence_ids(
        [row for template_rows in rows.values() for row in template_rows]
    )
    gate_rows = {
        action.action_template.pk: gate_consequences(action.action_template) for action in carded
    }
    # A social action aimed at others has a target once one is picked. One on oneself or on an
    # area resolves with none, so damage aimed at a target lands on the actor.
    untargeted = (ActionTargetType.SELF, ActionTargetType.AREA)
    listed_rows = [
        row for group in (rows, gate_rows) for listed in group.values() for row in listed
    ]
    killing_by_target = {
        has_target: killing_consequence_ids(character, listed_rows, has_target=has_target)
        for has_target in {
            action.action_template.target_type not in untargeted for action in carded
        }
    }
    value_table = load_value_table()
    sheet = character.character_sheet
    gathered: dict[int, ModifierBreakdown] = {}
    if sheet is not None:
        check_types = {
            action.action_template.check_type_id: action.action_template.check_type
            for action in carded
        }
        item_modifiers = equipped_item_check_modifiers(sheet, list(check_types.values()))
        active_conditions = character.conditions.active()
        tapers = load_taper_rules()
        gathered = {
            check_type_id: collect_check_modifiers(
                sheet,
                check_type,
                active_conditions=active_conditions,
                item_modifiers=item_modifiers.get(check_type_id, []),
                tapers=tapers,
            )
            for check_type_id, check_type in check_types.items()
        }
    for action in carded:
        template = action.action_template
        action.check_card = describe_check(
            character,
            template.check_type,
            None,
            rows[template.pk],
            earlier_rows=gate_rows[template.pk],
            value_table=value_table,
            hidden_ids=hidden_ids,
            killing_ids=killing_by_target[template.target_type not in untargeted],
            breakdown=gathered.get(template.check_type_id),
        )


def _validate_breakdown_inputs(
    breakdown: ModifierBreakdown | None, skip_fashion: bool, gathering_inputs: tuple
) -> None:
    if breakdown is not None and (
        skip_fashion or any(value is not None for value in gathering_inputs)
    ):
        msg = (
            "scene, extra_contributions, skip_fashion and active_conditions only shape a "
            "gathered breakdown"
        )
        raise ValueError(msg)


def describe_checks(  # noqa: PLR0913 - the inputs a roll takes, so a card matches its roll
    character: ObjectDB,
    check_type: CheckType,
    difficulties: Sequence[int | None],
    consequences: Sequence[WeightedConsequence] = (),
    *,
    extra_modifiers: int = 0,
    effort_level: str | None = None,
    fatigue_penalty: int = 0,
    specialization: Specialization | None = None,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    scene: Scene | None = None,
    extra_contributions: list[ModifierContribution] | None = None,
    skip_fashion: bool = False,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    situation_ctx: SituationContext | None = None,
    breakdown: ModifierBreakdown | None = None,
    viewer_is_staff: bool = False,
    value_table: ValueTable | None = None,
    hidden_ids: frozenset[int] | None = None,
    killing_ids: frozenset[int] | None = None,
    has_target: bool = False,
    earlier_rows: Sequence[WeightedConsequence] = (),
    active_conditions: Sequence[ConditionInstance] | None = None,
) -> list[CheckCard]:
    """``describe_check`` at each of ``difficulties``, in order, the roller read once.

    Only the difficulty differs between the cards, so the modifiers, the roller's points,
    the modifier lines and the hidden outcomes are read once for all of them.
    """
    gathering_inputs = (scene, extra_contributions, active_conditions)
    _validate_breakdown_inputs(breakdown, skip_fashion, gathering_inputs)
    sheet = character.character_sheet
    # The roll of a character with no sheet adds every contribution's value as it stands.
    sheetless_points: int | None = None
    if breakdown is None:
        if sheet is None:
            breakdown = ModifierBreakdown(contributions=list(extra_contributions or []))
            sheetless_points = sum(c.value for c in breakdown.contributions)
        else:
            breakdown = collect_check_modifiers(
                sheet,
                check_type,
                scene=scene,
                extra_contributions=extra_contributions,
                skip_fashion=skip_fashion,
                extra_traits=extra_traits,
                active_conditions=active_conditions,
            )
    if hidden_ids is None and len(difficulties) > 1:
        hidden_ids = hidden_consequence_ids(consequences)
    if killing_ids is None:
        killing_ids = killing_consequence_ids(
            character, [*consequences, *earlier_rows], has_target=has_target
        )
    standings = _standings(
        character,
        check_type,
        difficulties,
        extra_modifiers=extra_modifiers
        + (breakdown.extra_modifiers_total if sheetless_points is None else sheetless_points),
        effort_level=effort_level,
        fatigue_penalty=fatigue_penalty,
        specialization=specialization,
        level_override=level_override,
        stat_override=stat_override,
        extra_traits=extra_traits,
        situation_ctx=situation_ctx,
    )
    roller_level = (
        level_override if level_override is not None else get_character_path_level(character)
    )
    # Each row is sized and signed by what it counted for after the taper, the value the
    # stored outcome rows hold, so a card and the after-roll list read a modifier alike.
    counted_rows = [
        replace(contribution, value=counted)
        for contribution, counted in zip(
            breakdown.contributions, breakdown.counted_values(), strict=True
        )
    ]
    rows = visible_modifier_rows(counted_rows, is_staff=viewer_is_staff, is_roller=True)
    lines = modifier_lines(rows, roller_level=roller_level, table=value_table)
    cards: list[CheckCard] = []
    for standing in standings:
        rank_gap: int | None = None
        word: str | None = None
        bands: Sequence[SlidBand] = ()
        if standing is not None and standing.chart is not None:
            rank_gap = standing.chart_difference
            word = str(standing.chart.name)
            bands = standing.slid.bands
        results = _card_results(bands, consequences, hidden_ids, killing_ids, earlier_rows)
        cards.append(
            CheckCard(
                check_name=check_type.public_name,
                difficulty_word=word,
                rank_gap=rank_gap,
                can_kill=any(result.can_kill for result in results),
                results=results,
                modifiers=list(lines),
            )
        )
    return cards


def _standings(
    character: ObjectDB,
    check_type: CheckType,
    difficulties: Sequence[int | None],
    **roll_inputs: Any,
) -> list[CheckStanding | None]:
    """Where the roll stands against each difficulty; None for a contest.

    ``roll_inputs`` are ``_compute_check_breakdown``'s. The roller's points are computed for
    the first difficulty and read against the others.
    """
    points = None
    ranks = None
    standings: list[CheckStanding | None] = []
    for difficulty in difficulties:
        if difficulty is None:
            standings.append(None)
        elif points is None:
            points = _compute_check_breakdown(
                character,
                check_type,
                target_difficulty=difficulty,
                announce=False,
                **roll_inputs,
            )
            standings.append(points.standing)
        else:
            ranks = load_ranks() if ranks is None else ranks
            standings.append(
                resolve_standing(
                    points.total_points,
                    difficulty,
                    ranks=ranks,
                    roller_rank_shift=points.rank_shift,
                )
            )
    return standings
