"""Check resolution service functions."""

from bisect import bisect_right
from decimal import Decimal
from functools import partial
import logging
import random
from typing import TYPE_CHECKING, NamedTuple, cast

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Max, Q

from world.checks.constants import (
    BOTCH_SUCCESS_LEVEL_MAX,
    MODIFIER_SOURCE_LABEL_MAX_LENGTH,
    SUCCESS_TIER_MIN_LEVEL,
    ModifierLane,
    ModifierSourceKind,
)
from world.checks.modifier_values import (
    BaselineTable,
    TierTable,
    load_baselines,
    load_taper_rules,
    load_tier_table,
    load_value_table,
    strength_table,
)
from world.checks.outcome_models import ConsequenceOutcome, ConsequenceOutcomeModifier
from world.checks.outcome_tiers import lifted_outcome
from world.checks.scale_config import CheckScaleConfig
from world.checks.slide import CheckRoll, CheckStanding, resolve_standing
from world.checks.types import (
    CheckResult,
    ModifierBreakdown,
    ModifierContribution,
    round_half_up,
)
from world.classes.models import PathAspect
from world.progression.models import CharacterPathHistory
from world.progression.services.skill_development import (
    award_check_development,
    get_character_path_level,
)
from world.traits.constants import PrimaryStat
from world.traits.models import (
    CheckOutcome,
    PointConversionRange,
    ResultChart,
    ResultChartOutcome,
    Trait,
    TraitType,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType, CheckTypeCapabilityModifier, Consequence
    from world.checks.slide import RankStep
    from world.checks.types import ExtraTraitTerm, RollSnapshot, TaperRule
    from world.conditions.models import ConditionInstance
    from world.covenants.models import VowSituationalPerk
    from world.covenants.perks.context import SituationContext
    from world.covenants.perks.services import FiredPerk
    from world.items.models import ItemCheckModifier
    from world.mechanics.derived_amounts import DerivedInputs
    from world.mechanics.models import CharacterChallengeRecord, ModifierTarget
    from world.mechanics.types import ModifierSourceDetail
    from world.scenes.models import Interaction, Persona, Scene, SceneCheckModifier
    from world.skills.models import Specialization
    from world.traits.handlers import TraitHandler

logger = logging.getLogger(__name__)


def perform_check(  # noqa: PLR0913 - optional effort/fatigue params extend existing signature
    character: "ObjectDB",
    check_type: "CheckType",
    target_difficulty: int = 0,
    extra_modifiers: int = 0,
    effort_level: str | None = None,
    fatigue_penalty: int = 0,
    specialization: "Specialization | None" = None,
    *,
    situation_ctx: "SituationContext | None" = None,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
    breakdown: "ModifierBreakdown | None" = None,
    silent: bool = False,
    outcome_lift: int = 0,
) -> CheckResult:
    """
    Main check resolution function.

    1. Calculate weighted trait points using TraitHandler
    2. Calculate aspect bonus from path (a share of the class level's width, #5093)
    3. Calculate level points: the configured share of the class level's baseline
       (``level_points``, #2707, #5093) — a guaranteed term every check gets, on top of
       (not instead of) the aspect bonus
    4. Sum: trait_points + aspect_bonus + level_points + extra_modifiers + effort_modifier
       + fatigue_penalty
    5. Both totals -> band positions -> the slid chart (``world.checks.slide``, #4601)
    6. Roll 1-100, plus a fraction inside the face
    7. Apply rollmod: effective = max(1, min(100, roll + rollmod))
    8. Look up the outcome on the slid chart at the effective roll's position
    8b. Apply outcome guarantees (``_apply_outcome_guarantees``), then the lift
       (``outcome_lift``, #5381): the result moves up that many tiers
    9. Award check-based development points (#3039) via ``_award_check_development`` —
       the sole chokepoint for ``world.progression.services.skill_development
       .award_check_development``. Covers both the rolled path and the test-rig
       forced-outcome path (``_build_forced_check_result``) exactly once each.
    9b. Record a ``LegendContribution`` (#3463) when the character is acting
       under an open stakes contract, for end-of-unit Legend settlement. Hooked
       here for the same reason as step 9, and on both paths for the same reason.
    10. Return CheckResult

    Args:
        character: The character performing the check.
        check_type: The type of check being performed.
        target_difficulty: Target difficulty in points.
        extra_modifiers: Additional modifiers from caller (goals, magic, etc.).
        effort_level: Optional EffortLevel value. Applies effort check modifier.
        fatigue_penalty: Penalty from fatigue zone (caller-computed, typically negative).
        situation_ctx: (#2536, Task 5; ``.attacker`` added slice 3 Task 6) the
            checking character's own ``SituationContext`` — only
            ``.resolution`` (a ``CombatRoundContext`` or ``None``),
            ``.target``, and ``.attacker`` (the defense-side attacking
            entity, or ``None`` on offense) are read; ``.holder``/``.subject``
            are unused here (the checking character's ``CharacterSheet`` is
            resolved from ``character`` directly). ``None`` (the default) is
            byte-identical to pre-#2536 behavior — no query, no perk lookup.
            When provided, fires ``CHECK_BONUS`` situational perks
            (``world.covenants.perks``) scoped to ``check_type`` (or
            scope-less perks) and folds their vow-thread-sized magnitude
            into the same total ``extra_modifiers`` feeds — see
            ``_situational_perk_check_bonus``. It also fires
            ``TIER_FLOOR``/``BOTCH_IMMUNITY`` outcome guarantees (#2536 slice 2)
            AFTER the outcome lands (both the rolled and the test-rig forced
            path), raising the outcome to the effective floor when it landed
            below one and announcing only when a guarantee actually altered
            the outcome — see ``_apply_outcome_guarantees``.
        stat_override: (#2757; ``int`` form #2879) substitutes for the roll's STAT
            trait when the roll has at most one. The roll's stat is a STAT-type row on
            the check type or a STAT-type term in ``extra_traits`` (#5394: the magic
            check's Path stat is a term), and rows and terms are counted together.
            A ``str`` names a
            single trait to substitute directly. An ``int`` (0-10) instead blends
            strength/agility by that weight in tenths — 10 = pure strength, 0 = pure
            agility — via ``(strength * w + agility * (10 - w)) / 10``. ``None``
            (the default) is byte-identical to pre-#2757 behavior.
        extra_traits: (#4450) skill terms the caller adds at call time, treated like
            extra ``CheckTypeTrait`` rows: their weighted value is converted to points,
            they receive check-based development when ``effort_level`` is set (once per
            roll, even when the trait is also on the check type), and their trait ids
            ride the capability ``involved_traits``. ``()`` (the default) is
            byte-identical to before.
        breakdown: the modifier breakdown the caller gathered for this roll. It is carried
            onto the returned ``CheckResult.breakdown`` on the rolled and the forced-outcome
            path and is read by nothing in the roll itself. ``None`` (the default) leaves
            ``CheckResult.breakdown`` ``None``.
        silent: (#5403) a roll that must leave no trace the roller or anyone else could
            read: it records no ``LegendContribution``, awards no development points, kindles
            nothing for its odds and announces no vow perk, live or dormant. A caller that
            tells the roller of a success calls :func:`settle_silent_find` (#5618). Perks
            and outcome guarantees still count on the roll. Through
            ``perform_check_with_modifiers`` it also spends no once-only condition.
        outcome_lift: (#5381 ruling 36) how many tiers the result is lifted after it lands
            and after the outcome guarantees: 1 when the roller spent a reverie on this
            roll. The result moves to the next ``CheckOutcome`` above it by
            ``success_level``, once per tier of lift, and stops at the top tier
            (``world.checks.outcome_tiers.lifted_outcome``); it reads the whole tier table,
            so a lift can leave the roll's chart. It applies on the rolled and the
            forced-outcome path alike, and everything after it (development, the Legend
            contribution, the returned ``CheckResult``) sees the lifted outcome. ``0`` (the
            default) and anything below it lift nothing and run no query, byte-identical
            to before. The caller decides whether a lift is owed and takes its cost; this
            function only moves the result.
    """
    # Test-rig seam (NOT a production code path).
    from world.checks.test_helpers import _consume_forced_outcome, _record_capture  # noqa: PLC0415

    _record_capture(
        check_type=check_type,
        target_difficulty=target_difficulty,
        extra_traits=extra_traits,
        extra_modifiers=extra_modifiers,
        stat_override=stat_override,
        fatigue_penalty=fatigue_penalty,
    )

    forced_outcome = _consume_forced_outcome()
    if forced_outcome is not None:
        result = _build_forced_check_result(
            character=character,
            check_type=check_type,
            forced_outcome=forced_outcome,
            target_difficulty=target_difficulty,
            extra_modifiers=extra_modifiers,
            effort_level=effort_level,
            fatigue_penalty=fatigue_penalty,
            specialization=specialization,
            situation_ctx=situation_ctx,
            level_override=level_override,
            stat_override=stat_override,
            extra_traits=extra_traits,
            silent=silent,
            outcome_lift=outcome_lift,
        )
        result.breakdown = breakdown
        if not silent:
            _award_check_development(character, check_type, effort_level, extra_traits=extra_traits)
            _record_legend_contribution(character, check_type, result)
            _kindle_long_odds(character, result)
        return result

    check_breakdown = _compute_check_breakdown(
        character,
        check_type,
        target_difficulty=target_difficulty,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
        fatigue_penalty=fatigue_penalty,
        specialization=specialization,
        situation_ctx=situation_ctx,
        level_override=level_override,
        stat_override=stat_override,
        extra_traits=extra_traits,
        announce=not silent,
    )

    roll = random.randint(1, 100)  # noqa: S311
    rollmod = get_rollmod(character)
    effective_roll = max(1, min(100, roll + rollmod))
    # One roll: the face, plus where inside it the roll fell, so a slid chart's
    # fractional band edges count exactly (#4601). An unslid chart reads only the face.
    check_roll = CheckRoll(face=effective_roll, fraction=random.random())  # noqa: S311 # NOSONAR game RNG
    outcome = (
        check_breakdown.standing.slid.outcome_for(check_roll.position)
        if check_breakdown.chart
        else None
    )
    outcome = _apply_outcome_guarantees(
        character,
        outcome,
        check_breakdown.chart,
        situation_ctx,
        check_type,
        announce=not silent,
    )
    outcome = lifted_outcome(outcome, outcome_lift)

    result = _check_result(check_type, outcome, check_breakdown, effective_roll=effective_roll)
    result.breakdown = breakdown
    if not silent:
        _award_check_development(character, check_type, effort_level, extra_traits=extra_traits)
        _record_legend_contribution(character, check_type, result)
        _kindle_long_odds(character, result)
    return result


def settle_silent_find(character: "ObjectDB", result: "CheckResult") -> None:
    """Record what a silent roll earned, once it found what was hidden (#5618).

    A search rolls silently, because a roll made only when something is hidden would tell a
    searcher who missed that it is there. A find is no secret from its finder, so its Legend
    and its long odds count as for any roll, and it spends the once-only conditions that helped.
    """
    # Lazy import: world.conditions.services imports this module at load time.
    from world.conditions.services import spend_contributing_conditions  # noqa: PLC0415

    if result.breakdown is not None:
        spend_contributing_conditions(result.breakdown)
    _record_legend_contribution(character, result.check_type, result)
    _kindle_long_odds(character, result)


def _kindle_long_odds(character: "ObjectDB", result: "CheckResult") -> None:
    """Kindle the resonances a roll at long odds reaches (#5614).

    Hooked beside ``_award_check_development`` for the same reason: every production roll
    passes ``perform_check``, so the odds are read in one place, on the rolled path and the
    forced one. The chance is the roll's chance of a Success or better, read off the slid
    chart the roll used, the number its card shows. A roll with no chart (no standing, or a
    chart with no bands) has no odds and kindles nothing. Skips silently for a character with
    no ``CharacterSheet``.
    """
    standing = result.standing
    if standing is None or not standing.slid.bands:
        return
    sheet = character.character_sheet  # type: ignore[attr-defined] — typeclass extension
    if sheet is None:
        return

    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_situation  # noqa: PLC0415

    chance_percent = standing.slid.at_least(SUCCESS_TIER_MIN_LEVEL) * 100
    kindle_situation(
        [sheet],
        Situation.ROLL_AT_LONG_ODDS,
        chance_percent=chance_percent,
        outcome=result.outcome,
    )


def _record_legend_contribution(
    character: "ObjectDB",
    check_type: "CheckType",
    result: "CheckResult",
) -> None:
    """Record what this character just did, for end-of-unit Legend settlement (#3463).

    Hooked at the SAME chokepoint as ``_award_check_development`` and for the
    same reason its docstring gives: the action pipeline's public wrapper had
    zero production callers, so hooking there meant nothing ever accrued. Combat
    and scene resolution call ``perform_check`` directly, so this is the one
    place every production check path passes through.

    Writes only when the character is acting under an OPEN stakes contract —
    otherwise there is nothing at stake, nothing to settle against, and no row
    worth keeping. That keeps the ledger bounded to staked play rather than
    logging every roll in the game.

    ``was_crucial`` is derived from the served stake's severity, never authored
    per row. It gates only the automatic standout pass; a moment can be
    legendary without being mechanically decisive (see #3466), which is what
    player nomination is for.

    Skips silently for a character with no ``CharacterSheet`` (ephemeral NPC, GM
    puppet, any non-character object) and for a result with no outcome.
    """
    if result.outcome is None:
        return
    sheet = character.character_sheet  # type: ignore[attr-defined] — typeclass extension
    if sheet is None:
        return

    from world.scenes.beat_selectors import open_activation_for_scene  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.societies.constants import StakeSeverity  # noqa: PLC0415
    from world.societies.models import LegendContribution  # noqa: PLC0415

    activation = open_activation_for_scene(get_active_scene(character.location))
    if activation is None:
        return

    stake = activation.beat.stakes.order_by("-severity").first()
    LegendContribution.objects.create(
        character_sheet=sheet,
        activation=activation,
        check_type=check_type,
        stake=stake,
        success_level=result.success_level,
        was_crucial=stake is not None and stake.severity >= StakeSeverity.REMOVAL,
    )


def _award_check_development(
    character: "ObjectDB",
    check_type: "CheckType",
    effort_level: str | None,
    *,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> None:
    """Award check-based development points at the ``perform_check`` chokepoint (#3039).

    Previously this lived in ``world.fatigue.action_pipeline
    ._execute_action_with_fatigue``, whose public wrapper
    (``execute_action_with_fatigue``) had zero production callers — combat and
    scene action-resolution paths call ``perform_check``/``perform_check_with_modifiers``
    directly, so no character ever accrued weekly skill usage or development points.
    Hooking here instead covers every production check path in one place, including
    the test-rig forced-outcome path (deliberate — integration tests that force an
    outcome should observe the same accrual production checks do).

    Cheap short-circuit on ``effort_level is None``: ``award_check_development``
    itself also no-ops on ``None``, but checking here first skips the
    ``CharacterSheet`` lookup entirely for the (common) no-effort case.

    Skips silently, without raising, when *character* has no ``CharacterSheet``
    (an ephemeral NPC, a GM puppet, or any non-character object) — development
    points don't apply to non-characters.

    ``extra_traits`` (#4450) are call-time skill terms; each earns development like a
    check-type trait, and a trait that is both on the check type and a term earns once.
    """
    if effort_level is None:
        return

    sheet = character.character_sheet  # type: ignore[attr-defined] — ObjectDB typeclass extension
    if sheet is None:
        return

    award_check_development(
        character_sheet=sheet,
        check_type=check_type,
        effort_level=effort_level,
        path_level=get_character_path_level(character),
        extra_traits=extra_traits,
    )


def perform_check_with_modifiers(  # noqa: PLR0913 - mirrors perform_check signature
    character: "ObjectDB",
    check_type: "CheckType",
    target_difficulty: int = 0,
    extra_modifiers: int = 0,
    effort_level: str | None = None,
    fatigue_penalty: int = 0,
    specialization: "Specialization | None" = None,
    *,
    situation_ctx: "SituationContext | None" = None,
    level_override: int | None = None,
    scene: "Scene | None" = None,
    extra_contributions: "list[ModifierContribution] | None" = None,
    skip_fashion: bool = False,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
    silent: bool = False,
    outcome_lift: int = 0,
) -> CheckResult:
    """Run a check with all character modifiers gathered automatically.

    Thin wrapper around :func:`perform_check` that resolves the character's
    ``CharacterSheet`` and calls :func:`collect_check_modifiers` to gather
    condition, rollmod, scene, equipment, character, fashion, and capability
    contributions. The aggregator's ``.extra_modifiers_total`` is added to any
    caller-supplied ``extra_modifiers`` (additive, not replacing). CAPABILITY
    contributions are excluded from that sum because ``perform_check`` counts the
    same points itself (#4453); they stay in the breakdown as provenance.

    For sheet-less actors (GM puppets, companions with no ``CharacterSheet``),
    forwards to ``perform_check`` unchanged — no crash, no modifiers applied.

    Args:
        character: The character performing the check.
        check_type: The type of check being resolved.
        target_difficulty: Target difficulty in points.
        extra_modifiers: Additional modifiers from the caller. Added to the
            aggregator's total when a sheet exists.
        effort_level: Optional EffortLevel value.
        fatigue_penalty: Penalty from fatigue zone (typically negative).
        specialization: Optional skill specialization.
        situation_ctx: Optional SituationContext for situational perks.
        level_override: Optional level override (substitutes for resolved level).
        scene: Optional Scene — when provided, scene modifiers and the
            perception-relative fashion bonus apply. Omit when the check is
            performed outside an active scene.
        extra_contributions: Caller-supplied, already-labeled contributions
            forwarded to ``collect_check_modifiers``. On the sheet-less path,
            their ``.value`` is summed into ``extra_modifiers``.
        skip_fashion: When True, suppress the aggregator's location-derived
            FASHION block (caller supplies fashion via extra_contributions).
            Default False = byte-identical to prior behavior.
        extra_traits: (#4450) call-time skill terms; see :func:`perform_check`. Also
            forwarded to ``collect_check_modifiers`` so capability rows see the term
            traits as involved.
        silent: (#5403) see :func:`perform_check`. Once-only conditions still count on
            the roll, and none of them is spent.
        outcome_lift: (#5381) tiers the result is lifted after it lands; see
            :func:`perform_check`. Passed straight through; 0 lifts nothing.

    Returns:
        CheckResult from perform_check.
    """
    sheet = character.character_sheet
    if sheet is None:
        sheetless = ModifierBreakdown(contributions=list(extra_contributions or []))
        return perform_check(
            character,
            check_type,
            target_difficulty=target_difficulty,
            extra_modifiers=extra_modifiers + sum(c.value for c in sheetless.contributions),
            effort_level=effort_level,
            fatigue_penalty=fatigue_penalty,
            specialization=specialization,
            situation_ctx=situation_ctx,
            level_override=level_override,
            stat_override=stat_override,
            extra_traits=extra_traits,
            breakdown=sheetless,
            silent=silent,
            outcome_lift=outcome_lift,
        )
    breakdown = collect_check_modifiers(
        sheet,
        check_type,
        scene=scene,
        extra_contributions=extra_contributions,
        skip_fashion=skip_fashion,
        extra_traits=extra_traits,
    )
    result = perform_check(
        character,
        check_type,
        target_difficulty=target_difficulty,
        extra_modifiers=extra_modifiers + breakdown.extra_modifiers_total,
        effort_level=effort_level,
        fatigue_penalty=fatigue_penalty,
        specialization=specialization,
        situation_ctx=situation_ctx,
        level_override=level_override,
        stat_override=stat_override,
        extra_traits=extra_traits,
        breakdown=breakdown,
        silent=silent,
        outcome_lift=outcome_lift,
    )
    if not silent:
        # Lazy import: world.conditions.services imports this module at load time.
        from world.conditions.services import spend_contributing_conditions  # noqa: PLC0415

        spend_contributing_conditions(breakdown)
    return result


def _build_forced_check_result(  # noqa: PLR0913 - mirrors perform_check signature for test seam
    character: "ObjectDB",
    check_type: "CheckType",
    forced_outcome: CheckOutcome,
    target_difficulty: int,
    extra_modifiers: int,
    effort_level: str | None,
    fatigue_penalty: int,
    specialization: "Specialization | None" = None,
    situation_ctx: "SituationContext | None" = None,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
    silent: bool = False,
    outcome_lift: int = 0,
) -> CheckResult:
    """Build a synthetic CheckResult for the test-rig forced-outcome path.

    Computes real rank breakdowns from target_difficulty so callers that
    inspect ranks see something reasonable. Skips the dice roll entirely.
    NOT a production code path — only reached inside force_check_outcome().

    Outcome guarantees (#2536 slice 2, ``_apply_outcome_guarantees``) apply to
    forced outcomes too — the deterministic way tests exercise TIER_FLOOR /
    BOTCH_IMMUNITY (e.g. a forced botch through a botch-immune character's
    check comes out a plain failure), not just the real dice-roll path. The lift
    (``outcome_lift``, #5381) applies after them here as it does on a rolled check, so a
    test forces a tier and reads the tier a reverie lifts it to.
    """
    breakdown = _compute_check_breakdown(
        character,
        check_type,
        target_difficulty=target_difficulty,
        extra_modifiers=extra_modifiers,
        effort_level=effort_level,
        fatigue_penalty=fatigue_penalty,
        specialization=specialization,
        situation_ctx=situation_ctx,
        level_override=level_override,
        stat_override=stat_override,
        extra_traits=extra_traits,
        announce=not silent,
    )
    outcome = _apply_outcome_guarantees(
        character,
        forced_outcome,
        breakdown.chart,
        situation_ctx,
        check_type,
        announce=not silent,
    )
    outcome = lifted_outcome(outcome, outcome_lift)
    return _check_result(check_type, outcome, breakdown)


class _CheckBreakdown(NamedTuple):
    """The point/rank/chart breakdown shared by the rolled and forced check paths (#1688)."""

    trait_points: int
    specialization_points: int
    aspect_bonus: int
    level_points: int
    capability_points: int
    total_points: int
    roller_rank: "RankStep | None"
    target_rank: "RankStep | None"
    rank_difference: int
    chart: "ResultChart | None"
    standing: CheckStanding
    #: Whole ranks a card added to the roller's rank (#5381); ``standing`` already has them.
    rank_shift: int = 0


# A level's width is the step to the next row, so a lane needs two rows to have one.
_MIN_BASELINE_ROWS_FOR_WIDTH = 2


class DifficultyTables(NamedTuple):
    """The CHECK baselines and the level tiers, loaded once for a loop of difficulties (#5093).

    ``difficulty_points`` and ``difficulty_step_points`` each read the baseline rows (and the
    tier rows), a query per call. A loop over many authored levels (a mission node's support
    moves, a challenge's approaches, a room's challenge instances) loads these once with
    :func:`load_difficulty_tables` and passes them as ``tables``.
    """

    baselines: BaselineTable
    tiers: TierTable


def load_difficulty_tables() -> DifficultyTables:
    """Load the CHECK baselines and the level tiers, two queries."""
    return DifficultyTables(baselines=load_baselines(), tiers=load_tier_table())


def _level_baseline_or_zero(level: int, table: BaselineTable | None = None) -> int:
    """The CHECK lane's baseline at ``level``, or 0 where the ladder has nothing to scale against.

    ``BaselineTable.baseline``: level 0 is 0, a level below 0 mirrors its positive twin
    (``-n`` reads ``-baseline(n)``), and a positive level reads the row authored at exactly that
    level. A database with no CHECK baseline rows at all reads 0 for every level: nothing is
    authored, so there is nothing to scale against (an empty ``PointConversionRange`` converts
    to 0 the same way). Raises ``ModifierConfigError`` when the lane has rows and ``level`` has
    none of its own, so a level past the top row is an error and nothing fills it in.
    """
    if table is None:
        table = load_baselines()
    if not table.levels:
        return 0
    return table.baseline(level)


def level_strength(level: int, tables: DifficultyTables | None = None) -> int:
    """A level's strength in points: its CHECK baseline plus its tier jump (#5093).

    What an NPC of ``level`` opposes with and what a staff-set difficulty level asks of the
    roller: ``_level_baseline_or_zero`` plus ``tier_bonus``, the bonus of every ``LevelTier``
    the level has reached, added in full. A level below 0 mirrors the level above it:
    ``level_strength(-n) == -level_strength(n)``. 0 wherever the baseline is 0 (level 0, or no
    baseline rows), so a "no difficulty" level never picks up a tier. The one place a baseline
    and its tier jump are added: read it, never add ``level_baseline`` and ``tier_bonus`` by
    hand. A loop passes one ``tables`` (``load_difficulty_tables``) so the rows load once.
    Raises ``ModifierConfigError`` when a level past the authored rows is asked for.
    """
    if tables is None:
        tables = load_difficulty_tables()
    baseline = _level_baseline_or_zero(level, tables.baselines)
    if baseline == 0:
        return 0
    return baseline + tables.tiers.bonus(level)


def difficulty_points(level: int, tables: DifficultyTables | None = None) -> int:
    """An authored standalone difficulty level as the points a check rolls against (#5093).

    Every authored base difficulty (a lock, a cure, a recipe, a mission move) is a level, and
    a level is where its rank starts: its CHECK baseline plus its tier jump (``tier_bonus``).
    Level 0 means "no difficulty" and reads 0 points, so a row authored at 0 still asks nothing
    of the roller, and a level below 0 mirrors the level above it. A level past the top
    baseline raises ``ModifierConfigError``; a database with no baseline rows reads 0 (see
    ``_level_baseline_or_zero``). Callers pass the result as ``target_difficulty``. A loop over
    many levels passes one ``tables`` (``load_difficulty_tables``) so the rows load once.
    """
    return level_strength(level, tables)


def difficulty_step_points(
    tenths: int | Decimal, at_level: int, tables: DifficultyTables | None = None
) -> int:
    """An authored difficulty increment in tenths of a level as points at ``at_level`` (#5093).

    A per-step increment, or a difficulty added on top of another one, is a share of one
    level's width: ``tenths`` of ten make a whole level's width at ``at_level``. The caller
    names the level the increment sits on (the base difficulty's level, the opposing level,
    the character's own level). The width is read at exactly ``at_level``: level 0 reads the
    step from 0 to level 1, and a level ``-n`` reads the same width as level ``n``, so an
    increment on a "no difficulty" base still means something and one below 0 mirrors the one
    above. A database with no baseline rows reads 0; a level with rows whose step is missing
    raises ``ModifierConfigError``. Rounded half up, so 0 tenths is 0 points and any positive
    increment keeps its sign. A loop passes one ``tables`` (``load_difficulty_tables``) so the
    baseline rows load once.
    """
    if tenths == 0:
        return 0
    table = load_baselines() if tables is None else tables.baselines
    if not table.levels:
        return 0
    return round_half_up(Decimal(tenths) * table.width(at_level) / 10)


def bonus_points(
    tenths: int | Decimal,
    character: "ObjectDB",  # noqa: OBJECTDB_PARAM - whoever rolls, as in perform_check
    *,
    level: int | None = None,
) -> int:
    """A typed bonus or penalty in tenths of a rank, as points for ``character`` (#6099).

    A bonus is never a fixed number of points: +4 is 40% of a rank, whatever a rank costs
    at the character's level. ``level`` stands in for her own, and is given when nobody rolls.
    The top level of the ladder has no step above it, so a rank there costs what the last step
    cost. A database with no baseline rows has no rank to measure, so there a tenth is one point.
    """
    if tenths == 0:
        return 0
    levels = load_baselines().levels
    if not levels:
        return int(tenths)
    at_level = get_character_path_level(character) if level is None else level
    if at_level == levels[-1]:
        at_level -= 1
    return difficulty_step_points(tenths, at_level)


def difficulty_level_for_points(points: int) -> int:
    """The level whose strength is nearest ``points``, ties to the lower level (#5093).

    The inverse of :func:`difficulty_points` for a difficulty computed at runtime in points
    (a code constant, an accuser's roll) that has to be stored where staff author a level. A
    level's strength is its baseline plus its tier jump, so a level just across a tier start
    sits a whole tier bonus above the one before it. The candidates are level 0 (0 points) and
    every authored level, so 10 points reads level 1 (18) and a trivial 5 reads level 0. A
    database with no baseline rows reads 0.
    """
    table = strength_table()
    strengths = table.baselines
    index = bisect_right(strengths, points) - 1
    lower_level, lower = (table.levels[index], strengths[index]) if index >= 0 else (0, 0)
    if index + 1 >= len(table.levels):
        return lower_level
    upper_level, upper = table.levels[index + 1], strengths[index + 1]
    return upper_level if upper - points < points - lower else lower_level


def level_points(
    level: int, tables: DifficultyTables | None = None, level_share: Decimal | None = None
) -> int:
    """The level term of a roll at ``level``: ``level_share`` of its baseline plus its tier jump.

    The one place the character's level becomes points, replacing the old per-level
    coefficient. ``CheckScaleConfig.level_share`` and the CHECK baselines are rows; with
    share 0.5 and a level-11 baseline of 98 the share term is 49. Rounded half up. The tier
    jump (``tier_bonus``, #5093) is added in full and is not multiplied by the share, so
    crossing into a new tier is worth the row's whole bonus. 0 at level 0 and on a database
    with no baseline rows (see ``_level_baseline_or_zero``, which raises for a level past the
    top row). A caller valuing many levels (the tuning dashboard's Scaling settings panel)
    passes one ``tables`` (``load_difficulty_tables``) and the ``level_share`` it read, so
    nothing loads per level; by default both are read here.
    """
    baseline = _level_baseline_or_zero(level, None if tables is None else tables.baselines)
    if baseline == 0:
        return 0
    if level_share is None:
        level_share = CheckScaleConfig.get_singleton().level_share
    share_term = round_half_up(level_share * baseline)
    tiers = load_tier_table() if tables is None else tables.tiers
    return share_term + tiers.bonus(level)


def _compute_check_breakdown(  # noqa: PLR0913 - keyword-only check params mirror perform_check
    character: "ObjectDB",
    check_type: "CheckType",
    *,
    target_difficulty: int,
    extra_modifiers: int,
    effort_level: str | None,
    fatigue_penalty: int,
    specialization: "Specialization | None",
    situation_ctx: "SituationContext | None" = None,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
    announce: bool = True,
) -> _CheckBreakdown:
    """Compute stat + skill + specialization + aspect + level points, ranks, and chart

    (no dice roll). Shared by ``perform_check`` (which then rolls) and the forced-outcome
    test path (which supplies the outcome directly) — the single source of the check's
    point math. Level contributes ``level_points(level)`` on its own (#2707, #5093) in
    addition to scaling the aspect bonus below — a guaranteed term, not a replacement for it.

    ``level_override`` (#2707 whole-branch-review fix): when ``None`` (every existing
    caller), behavior is byte-identical to before — ``level`` comes from
    ``get_character_path_level(character)``. When set, it SUBSTITUTES for that resolved
    level in both the ``level_points`` term and the ``_calculate_aspect_bonus`` call — it
    never adds to the character's own level. This exists for opponents whose authored
    level isn't reachable through ``character``'s own ``CharacterClassLevel`` rows, e.g. a
    ``CombatOpponent`` (an ephemeral NPC with no class-level rows behind its objectdb,
    which would otherwise floor at 1 regardless of its authored level).

    The Audere / Audere Majora ``check_level_bonus`` (#4147) is added only on the
    resolved-level path (``level_override is None``); an override is used as given.

    ``extra_traits`` (#4450): call-time skill terms added to the trait points and the
    capability ``involved_traits`` exactly like extra ``CheckTypeTrait`` rows.

    Ranks and the chart come from ``world.checks.slide.resolve_standing`` (#4601): both
    full totals' band positions and the fractional rank difference, modifiers included
    (#4723). ``rank_difference`` is the whole difference of the chart the roll uses.

    ``announce=False`` (a check card, #5373) counts the situational perk points the roll
    would count but announces nothing, live or dormant: a card is built before the roll
    and the roll announces its own firings.
    """
    handler: TraitHandler = character.traits  # type: ignore[attr-defined] — ObjectDB typeclass extension
    if level_override is not None:
        level = level_override
    else:
        from world.magic.audere import audere_check_level_bonus  # noqa: PLC0415

        level = get_character_path_level(character) + audere_check_level_bonus(character)
    from world.fatigue.services import effort_check_modifier  # noqa: PLC0415 - imports us

    effort_modifier = effort_check_modifier(effort_level) if effort_level else 0

    trait_points = _calculate_trait_points(
        handler, check_type, stat_override=stat_override, extra_traits=extra_traits
    )
    specialization_points = _calculate_specialization_points(character, check_type, specialization)
    aspect_bonus = _calculate_aspect_bonus(character, check_type, level)
    level_term = level_points(level)
    capability_points = _calculate_capability_points(
        character, check_type, extra_traits=extra_traits
    )
    perk_bonus = _situational_perk_check_bonus(
        character, check_type, situation_ctx, announce=announce
    )
    total_points = (
        trait_points
        + specialization_points
        + aspect_bonus
        + level_term
        + capability_points
        + extra_modifiers
        + perk_bonus
        + effort_modifier
        + fatigue_penalty
    )

    rank_shift = social_rank_shift(character, check_type)
    standing = resolve_standing(total_points, target_difficulty, roller_rank_shift=rank_shift)

    return _CheckBreakdown(
        trait_points=trait_points,
        specialization_points=specialization_points,
        aspect_bonus=aspect_bonus,
        level_points=level_term,
        capability_points=capability_points,
        total_points=total_points,
        roller_rank=standing.roller.rank,
        target_rank=standing.target.rank,
        rank_difference=standing.chart_difference,
        chart=standing.chart,
        standing=standing,
        rank_shift=rank_shift,
    )


def social_rank_shift(character: "ObjectDB", check_type: "CheckType") -> int:
    """Whole ranks a card adds to the ROLLER's rank on a social check (#5381 call 102).

    The one reader of the lever ``check_rank`` / ``social`` (Insufferably Smug is +1: the
    character "makes every social check one rank higher", and "the rank is raised before
    it is compared with the difficulty"). A check is social when its category says so
    (``CheckCategory.is_social``), never by the category's name. 0, with no query, for
    any other check, for a roller with no sheet, and for a mocked check type (combat
    resolver tests pass a MagicMock, as ``_niche_botch_immune`` notes). On a social check
    it costs one query to find the target, and nothing more while staff have not
    authored it.
    """
    from django.db.models import Model as _DjangoModel  # noqa: PLC0415

    if not isinstance(check_type, _DjangoModel) or not check_type.category.is_social:
        return 0
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.mechanics.constants import (  # noqa: PLC0415
        CHECK_RANK_CATEGORY_NAME,
        CHECK_RANK_SOCIAL_TARGET_NAME,
    )
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    sheet = _sheet_or_none(character)
    if not isinstance(sheet, CharacterSheet):
        return 0
    return lever_total(sheet, CHECK_RANK_CATEGORY_NAME, CHECK_RANK_SOCIAL_TARGET_NAME)


def _situational_perk_check_bonus(
    character: "ObjectDB",
    check_type: "CheckType",
    situation_ctx: "SituationContext | None",
    *,
    announce: bool = True,
) -> int:
    """Σ fired ``CHECK_BONUS`` situational perks, each a share of one level's width at the
    rung of its holder's vow thread (#2536, Task 5; #5093).

    Mirrors ``vow_situational_power_term``'s arithmetic exactly (same
    vow-thread sizing, same integer truncation after summing in
    ``Decimal``, through ``sum_potency_scaled_magnitudes``) but scopes fired perks to
    ``check_type``: a perk with
    ``check_type=None`` fires on any check; a perk scoped to a specific
    ``CheckType`` fires only when it matches THIS check. Also applies
    ``perks.services.perk_scope_matches`` (#2536 slice 3) — the shared
    mission/battle scope filter both this function and
    ``vow_situational_power_term`` run every fired perk through.

    ``announce=False`` counts the same points and announces nothing (a check card, #5373);
    it also skips the dormant pass, which only ever announces.

    Returns 0 with no query beyond resolving the character's
    ``CharacterSheet`` when ``situation_ctx`` is ``None`` — the
    byte-identical default every pre-#2536 ``perform_check`` caller takes.
    A character with no ``CharacterSheet`` (``sheet_data``) also contributes
    0 and never raises — mirrors the guard in ``_calculate_capability_points``.

    Announces (#2536 Task 6) every check-type-scoped firing exactly once
    here — this function is called exactly once per ``perform_check``
    breakdown computation (the normal-roll and test-rig forced-outcome
    branches are mutually exclusive, never both), so this is the ONE place
    a CHECK_BONUS firing can be announced without risking a double-announce.
    See ``perks.services.announce_fired_perks``'s docstring.

    Makes ONE dormant pass right after computing the live firings (#2536
    slice 3, Task 7 — ruling 2's "loud OFF state"): a DISENGAGED role that
    would have answered this check announces the dormant line to the
    subject alone, respecting the SAME ``check_type`` + scope filters the
    live set goes through — see ``perks.services.dormant_perk_firings``/
    ``announce_dormant_perks``. Fires even when ``fired`` (the live,
    engaged set) is empty — a wholly-disengaged vow has no live firings at
    all, but that is exactly the case ruling 2 wants to be loud about.
    """
    if situation_ctx is None:
        return 0

    try:
        sheet = character.sheet_data  # type: ignore[attr-defined] — ObjectDB typeclass extension
    except (ObjectDoesNotExist, AttributeError):
        return 0

    from world.covenants.perks.constants import PerkEffectKind  # noqa: PLC0415
    from world.covenants.perks.services import (  # noqa: PLC0415
        announce_dormant_perks,
        announce_fired_perks,
        applicable_perks,
        dormant_perk_firings,
        mission_category_ids_for,
        perk_scope_matches,
        sum_potency_scaled_magnitudes,
    )

    fired = applicable_perks(
        sheet,
        effect_kind=PerkEffectKind.CHECK_BONUS,
        resolution=situation_ctx.resolution,
        target=situation_ctx.target,
        attacker=situation_ctx.attacker,
    )

    if announce:
        dormant = dormant_perk_firings(
            sheet,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            resolution=situation_ctx.resolution,
            target=situation_ctx.target,
            mission=situation_ctx.mission,
            battle_action_kind=situation_ctx.battle_action_kind,
            attacker=situation_ctx.attacker,
            roll_kind=situation_ctx.roll_kind,
            roll_kind_perks_only=situation_ctx.roll_kind_perks_only,
        )
        if dormant:
            dormant_scoped = [
                firing
                for firing in dormant
                if firing.perk.check_type_id is None or firing.perk.check_type_id == check_type.pk
            ]
            announce_dormant_perks(dormant_scoped, subject=sheet)

    scoped = [
        firing
        for firing in fired
        if firing.perk.check_type_id is None or firing.perk.check_type_id == check_type.pk
    ]
    # #2536 slice 3 review fix: hoist the mission-category set ONCE for this
    # resolution rather than re-querying it per scoped perk below.
    mission_category_ids = mission_category_ids_for(situation_ctx)
    scoped = [
        f
        for f in scoped
        if perk_scope_matches(f.perk, situation_ctx, mission_category_ids=mission_category_ids)
    ]
    if not scoped:
        return 0

    if announce:
        announce_fired_perks(scoped, subject=sheet, location=character.location)

    return sum_potency_scaled_magnitudes(scoped)


def floor_check_outcome(result: CheckResult, floor_success_level: int) -> CheckResult:
    """Raise a result that rolled below ``floor_success_level`` to the lowest outcome at it (#5424).

    Only the outcome changes; the points stay as rolled, so everything that reads ``outcome``
    sees the floored result. A result already at or above the floor, and a floor no outcome
    reaches, come back unchanged. An Ultimate's cast roll floors at the lowest success, and the
    impact roll of a landed attack floors under the attack's grade.
    """
    if result.outcome is not None and result.outcome.success_level >= floor_success_level:
        return result
    floor = (
        CheckOutcome.objects.filter(success_level__gte=floor_success_level)
        .order_by("success_level")
        .first()
    )
    if floor is None:
        return result
    return result.with_outcome(floor)


def cap_check_outcome(result: CheckResult, ceiling_success_level: int) -> CheckResult:
    """Lower a result above ``ceiling_success_level`` to the highest outcome at it (#5424).

    The mirror of ``floor_check_outcome``: only the outcome changes, the points stay as rolled. A
    result already at or below the ceiling, and a ceiling no outcome sits at or under, come back
    unchanged. A defender's toughness roll is capped by the grade of the blow it answers.
    """
    if result.outcome is None or result.outcome.success_level <= ceiling_success_level:
        return result
    ceiling = (
        CheckOutcome.objects.filter(success_level__lte=ceiling_success_level)
        .order_by("-success_level")
        .first()
    )
    if ceiling is None:
        return result
    return result.with_outcome(ceiling)


def _guarantee_floor(
    perk: "VowSituationalPerk",
    *,
    raw_level: int,
    non_botch_floor: int,
    is_secondary: bool = False,
) -> int | None:
    """The floor a TIER_FLOOR/BOTCH_IMMUNITY perk demands against ``raw_level``,
    or ``None`` when it never applies here (#2536 slice 2/3). Shared by the
    live-binding computation and the dormant "would it have bound" check in
    ``_apply_outcome_guarantees`` — one rule, one place.

    ``is_secondary`` (#2641): a secondary-sourced TIER_FLOOR guarantee is one
    tier weaker than authored (``floor_success_level - 1``) — outcome
    guarantees from a secondary vow fire, but softer, per the ratified rule.
    BOTCH_IMMUNITY is deliberately left UNWEAKENED (judgment call — it has no
    numeric field to soften; the guarantee is binary, and "half-immune to a
    botch" has no coherent meaning).
    """
    from world.covenants.perks.constants import PerkEffectKind  # noqa: PLC0415

    if perk.effect_kind == PerkEffectKind.TIER_FLOOR:
        floor = perk.floor_success_level
        return floor - 1 if is_secondary else floor
    # BOTCH_IMMUNITY -- binds only against an actual botch. Unweakened for secondaries.
    return non_botch_floor if raw_level <= BOTCH_SUCCESS_LEVEL_MAX else None


def _announce_dormant_outcome_guarantees(
    sheet: "CharacterSheet",
    situation_ctx: "SituationContext",
    kinds: tuple[str, ...],
    raw_level: int,
) -> None:
    """The dormant half of ``_apply_outcome_guarantees`` (#2536 slice 3, Task 7 —
    ruling 2's "loud OFF state"), split out to keep the main function's
    branching within the complexity budget. Announces a DISENGAGED guarantee
    perk only when it WOULD have bound against the RAW outcome — never merely
    because a disengaged perk exists.
    """
    from world.covenants.perks.services import (  # noqa: PLC0415
        announce_dormant_perks,
        dormant_perk_firings,
    )

    dormant = dormant_perk_firings(
        sheet,
        effect_kind=kinds,
        resolution=situation_ctx.resolution,
        target=situation_ctx.target,
        mission=situation_ctx.mission,
        battle_action_kind=situation_ctx.battle_action_kind,
        attacker=situation_ctx.attacker,
    )
    if not dormant:
        return

    non_botch_floor = BOTCH_SUCCESS_LEVEL_MAX + 1
    would_have_bound = []
    for firing in dormant:
        floor = _guarantee_floor(
            firing.perk,
            raw_level=raw_level,
            non_botch_floor=non_botch_floor,
            is_secondary=firing.is_secondary,
        )
        if floor is not None and floor > raw_level:
            would_have_bound.append(firing)
    if would_have_bound:
        announce_dormant_perks(would_have_bound, subject=sheet)


def _apply_outcome_guarantees(  # noqa: PLR0913 - one flag past the roll's own five facts
    character: "ObjectDB",
    outcome: "CheckOutcome | None",
    chart: "ResultChart | None",
    situation_ctx: "SituationContext | None",
    check_type: "CheckType",
    *,
    announce: bool = True,
) -> "CheckOutcome | None":
    """Raise ``outcome`` to the effective TIER_FLOOR / BOTCH_IMMUNITY floor (#2536 slice 2).

    Apostate's principle: you can't botch at the thing your character is
    specifically here to do — outcome GUARANTEES, not numeric bonuses. Both
    kinds fire through ``applicable_perks`` in ONE call (tuple effect_kind) and
    are ABSOLUTE: no thread-level scaling, no thread-level gate (ungated ruling,
    2026-07-20). A TIER_FLOOR firing guarantees ``success_level >=
    perk.floor_success_level``; a BOTCH_IMMUNITY firing only binds when the raw
    outcome is a botch (``success_level <= BOTCH_SUCCESS_LEVEL_MAX``) and floors
    it at the least-bad non-botch level. The replacement outcome is the chart's
    lowest outcome at/above the effective floor, falling back to the global
    ``CheckOutcome`` table when the chart has none (degenerate charts, forced
    outcomes without chart rows). Announces ONLY the binding perks, ONLY when
    the outcome actually changed — a guarantee that didn't bind is silence, not
    spam. ``outcome=None`` returns unchanged with zero queries. ``announce=False`` (a silent
    roll, #5403) applies the same floors and announces neither a binding nor a dormant perk.

    **Niche botch immunity (#4386):** a raw botch also reads the character's
    ``botch_immunity`` modifier targets scoped to ``check_type`` or its category
    (``is_botch_immune``). A positive total adds the non-botch floor to the same
    floor list the vow perks build, so one ``_lowest_outcome_at_or_above`` call
    applies the highest. This route needs no ``situation_ctx`` (it runs on every
    check) and announces nothing to the room: the roller's own breakdown carries a
    "Cannot botch" line instead (``collect_check_modifiers``). Vow perks still
    need a ``situation_ctx``; without one they neither fire nor make a dormant pass.

    Makes ONE dormant pass right after computing the live firings (#2536
    slice 3, Task 7 — ruling 2's "loud OFF state"): a DISENGAGED guarantee
    perk announces only when it WOULD have bound — its floor (or, for
    BOTCH_IMMUNITY, the non-botch floor against an actual raw botch) exceeds
    the RAW outcome's ``success_level`` — never merely because a disengaged
    perk exists. Runs whether or not the live set has any binding perk: a
    wholly-disengaged vow has no live firings at all, which is exactly the
    case ruling 2 wants to be loud about.

    **Secondary-vow weakening (#2641):** a secondary-sourced (``firing
    .is_secondary``) TIER_FLOOR guarantee binds one tier weaker than authored
    (``floor_success_level - 1`` — see ``_guarantee_floor``); BOTCH_IMMUNITY
    still fires at full strength for a secondary (deliberately unweakened —
    it has no numeric field to soften).
    """
    if outcome is None:
        return outcome
    if situation_ctx is not None and situation_ctx.roll_kind_perks_only:
        # An enchanted Strike's technique roll (#5092): outcome guarantees belong to the
        # Strike's hit roll and bind there once (ADR-5026).
        return outcome

    raw_level = int(outcome.success_level)
    floors: list[int] = []
    if raw_level <= BOTCH_SUCCESS_LEVEL_MAX and _niche_botch_immune(character, check_type):
        floors.append(BOTCH_SUCCESS_LEVEL_MAX + 1)

    sheet, binding = _binding_vow_guarantees(character, situation_ctx, raw_level, announce=announce)
    floors.extend(floor for floor, _firing in binding)
    if not floors:
        return outcome

    replacement = _lowest_outcome_at_or_above(chart, max(floors))
    if replacement is None or replacement.success_level <= raw_level:
        # Capped at the chart's best outcome (#4601): nothing on this chart is better.
        return outcome

    if binding and announce:
        from world.covenants.perks.services import announce_fired_perks  # noqa: PLC0415

        announce_fired_perks(
            [firing for _floor, firing in binding], subject=sheet, location=character.location
        )
    return replacement


def _sheet_or_none(character: "ObjectDB") -> "CharacterSheet | None":
    """The character's sheet, or ``None`` for a sheet-less actor (a GM puppet, a raw object)."""
    try:
        return character.sheet_data  # type: ignore[attr-defined] — ObjectDB typeclass extension
    except (ObjectDoesNotExist, AttributeError):
        return None


def _niche_botch_immune(character: "ObjectDB", check_type: "CheckType") -> bool:
    """Whether ``character`` holds botch immunity at ``check_type`` from a modifier (#4386).

    A sheet-less actor is never immune; a mocked check type (combat resolver tests pass a
    MagicMock) is skipped, as ``collect_check_modifiers`` skips it.
    """
    from django.db.models import Model as _DjangoModel  # noqa: PLC0415

    if not isinstance(check_type, _DjangoModel):
        return False
    sheet = _sheet_or_none(character)
    if sheet is None:
        return False
    return is_botch_immune(sheet, check_type)


def _binding_vow_guarantees(
    character: "ObjectDB",
    situation_ctx: "SituationContext | None",
    raw_level: int,
    *,
    announce: bool = True,
) -> "tuple[CharacterSheet | None, list[tuple[int, FiredPerk]]]":
    """The vow perk half of ``_apply_outcome_guarantees`` (#2536 slice 2/3).

    Returns the sheet and each live TIER_FLOOR/BOTCH_IMMUNITY firing whose floor exceeds
    ``raw_level``, as ``(floor, firing)``, after the dormant pass. No firings, and no
    query, without a ``situation_ctx`` or a sheet.
    """
    if situation_ctx is None:
        return None, []
    sheet = _sheet_or_none(character)
    if sheet is None:
        return None, []

    from world.covenants.perks.constants import PerkEffectKind  # noqa: PLC0415
    from world.covenants.perks.services import applicable_perks  # noqa: PLC0415

    kinds = (PerkEffectKind.TIER_FLOOR, PerkEffectKind.BOTCH_IMMUNITY)
    non_botch_floor = BOTCH_SUCCESS_LEVEL_MAX + 1

    fired = applicable_perks(
        sheet,
        effect_kind=kinds,
        resolution=situation_ctx.resolution,
        target=situation_ctx.target,
        attacker=situation_ctx.attacker,
    )

    if announce:
        _announce_dormant_outcome_guarantees(sheet, situation_ctx, kinds, raw_level)

    binding: list[tuple[int, FiredPerk]] = []
    for firing in fired:
        floor = _guarantee_floor(
            firing.perk,
            raw_level=raw_level,
            non_botch_floor=non_botch_floor,
            is_secondary=firing.is_secondary,
        )
        if floor is not None and floor > raw_level:
            binding.append((floor, firing))
    return sheet, binding


def botch_floor_level(levels: "Iterable[int]") -> int | None:
    """The success level a botch rises to on a chart with ``levels`` (#4386).

    The lowest level at or above ``BOTCH_SUCCESS_LEVEL_MAX + 1``; when the chart has
    none, its highest level. ``None`` for no levels. The same rule
    ``_lowest_outcome_at_or_above`` applies to a chart's rows, for the odds previews
    (``matchup_bands``, ``compute_matchup``) that work from levels alone.
    """
    ordered = sorted(set(levels))
    if not ordered:
        return None
    non_botch_floor = BOTCH_SUCCESS_LEVEL_MAX + 1
    return next((level for level in ordered if level >= non_botch_floor), ordered[-1])


def botch_immunity_sources(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    active_conditions: "Sequence[ConditionInstance] | None" = None,
) -> list[ModifierContribution]:
    """Every source the character holds on the botch_immunity targets for ``check_type``.

    #4386. One contribution per source, across the active targets scoped to the check type
    or its category (``ModifierTarget.botch_immunity_targets_for``): CHARACTER rows
    (distinctions, achievements, forms) and worn crafted pieces through
    ``modifier_target_contributions``, conditions through
    ``get_condition_modifier_breakdown``. This list only NAMES the sources on the "Cannot
    botch" lines; whether the character is immune is ``is_botch_immune``'s spec sum, never
    this list's (a sized distinction is priced from the check lane's table here, so the
    two sums can differ). No query once the target cache is built and no target is
    authored.
    """
    from world.conditions.services import get_condition_modifier_breakdown  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    sources: list[ModifierContribution] = []
    for target in ModifierTarget.botch_immunity_targets_for(check_type):
        sources.extend(
            modifier_target_contributions(character_sheet, target, lane=ModifierLane.CHECK)
        )
        sources.extend(
            ModifierContribution(
                source_kind=ModifierSourceKind.CONDITION, source_label=label, value=value
            )
            for label, value in get_condition_modifier_breakdown(
                character_sheet, target, unscaled=True, active_conditions=active_conditions
            )
            if value != 0
        )
    return sources


def is_botch_immune(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    active_conditions: "Sequence[ConditionInstance] | None" = None,
) -> bool:
    """Whether the character cannot botch at ``check_type`` (#4386).

    The spec's sum: ``get_modifier_total + get_condition_modifier_total`` over the active
    botch_immunity targets scoped to the check type or its category, positive. The amount
    does not matter, and a condition's stage multiplier never scales it (#5424): immunity is
    yes or no. No query once the target cache is built and no target is authored.
    """
    from world.conditions.services import get_condition_modifier_total  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415
    from world.mechanics.services import get_modifier_total  # noqa: PLC0415

    total = sum(
        get_modifier_total(character_sheet, target)
        + get_condition_modifier_total(
            character_sheet, target, unscaled=True, active_conditions=active_conditions
        )
        for target in ModifierTarget.botch_immunity_targets_for(check_type)
    )
    return total > 0


def _botch_immunity_contributions(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    active_conditions: "Sequence[ConditionInstance] | None" = None,
) -> list[ModifierContribution]:
    """The "Cannot botch: <source>" breakdown lines for an immune character (#4386).

    One value-0 BOTCH_IMMUNITY line per positive source, so the roll's totals, taper and
    ``extra_modifiers_total`` are unchanged. Empty when ``is_botch_immune`` says the
    character is not immune. A label is cut to what a recorded modifier row holds.
    """
    if not is_botch_immune(character_sheet, check_type, active_conditions):
        return []
    return [
        ModifierContribution(
            source_kind=ModifierSourceKind.BOTCH_IMMUNITY,
            source_label=f"Cannot botch: {source.source_label}"[:MODIFIER_SOURCE_LABEL_MAX_LENGTH],
            value=0,
        )
        for source in botch_immunity_sources(character_sheet, check_type, active_conditions)
        if source.value > 0
    ]


def _lowest_outcome_at_or_above(chart: "ResultChart | None", floor: int) -> "CheckOutcome | None":
    """The least-good outcome satisfying a guarantee floor, capped at the chart's best.

    Chart-scoped: the chart's lowest outcome at or above the floor; when the chart has
    none, its best outcome (#4601, #4551 section 5.2 step 4: a guarantee never produces an
    outcome the chart lacks, so a Success floor on an impossible chart gives its least
    bad outcome, never Success). The global ``CheckOutcome`` table is the fallback only
    when there is no chart (forced outcomes without chart rows). ``None`` when nothing
    is authored (the guarantee is then a no-op; never invent rows).
    """
    if chart is not None:
        rows = list(
            ResultChartOutcome.objects.filter(chart=chart)
            .select_related("outcome")
            .order_by("outcome__success_level")
        )
        if rows:
            at_or_above = [row for row in rows if row.outcome.success_level >= floor]
            return (at_or_above[0] if at_or_above else rows[-1]).outcome
    return CheckOutcome.objects.filter(success_level__gte=floor).order_by("success_level").first()


def mirrored_outcome(outcome: "CheckOutcome") -> "CheckOutcome | None":
    """The outcome on the other side of a resisted roll (#4418).

    When a PC resists an NPC's action, the PC's outcome read from the NPC's side: the
    row whose ``success_level`` is the negation of ``outcome``'s. With no exact row, the
    nearest row on the same side of zero, the milder one on a tie. A zero outcome mirrors
    to itself. ``None`` only when no row sits on the mirrored side at all.
    """
    if outcome.success_level == 0:
        return outcome
    target = -outcome.success_level
    exact = CheckOutcome.objects.filter(success_level=target).order_by("name").first()
    if exact is not None:
        return exact
    if target > 0:
        candidates = CheckOutcome.objects.filter(success_level__gt=0)
    else:
        candidates = CheckOutcome.objects.filter(success_level__lt=0)
    return min(
        candidates.order_by("name"),
        key=lambda row: (abs(row.success_level - target), abs(row.success_level)),
        default=None,
    )


def compute_check_rating(  # noqa: PLR0913 - keyword-only check params mirror perform_check
    character: "ObjectDB",
    check_type: "CheckType",
    extra_modifiers: int = 0,
    *,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> int:
    """Return *character*'s pre-roll rating (total points) for *check_type* — no dice roll.

    Reuses :func:`_compute_check_breakdown`, the single source of the check's point math
    shared by :func:`perform_check` and the forced-outcome test path, so any caller that
    needs to *compare* a character's standing in two ``CheckType``s (e.g. picking the
    better of two reaction approaches) does so deterministically. ADR-0019 keeps the one
    dice roll inside ``perform_check``/``resolve_challenge`` — this helper never rolls.

    ``level_override`` (#2707 whole-branch-review fix): forwarded to
    ``_compute_check_breakdown`` unchanged — ``None`` (the default, every pre-existing
    caller) is byte-identical to today; a value SUBSTITUTES for ``character``'s resolved
    level rather than adding to it. See that function's docstring.
    """
    breakdown = _compute_check_breakdown(
        character,
        check_type,
        target_difficulty=0,
        extra_modifiers=extra_modifiers,
        effort_level=None,
        fatigue_penalty=0,
        specialization=None,
        level_override=level_override,
        stat_override=stat_override,
        extra_traits=extra_traits,
    )
    return breakdown.total_points


def _check_result(
    check_type: "CheckType",
    outcome: "CheckOutcome | None",
    breakdown: _CheckBreakdown,
    effective_roll: int = 0,
) -> CheckResult:
    """Assemble a CheckResult from a breakdown + the resolved (rolled or forced) outcome."""
    return CheckResult(
        check_type=check_type,
        outcome=outcome,
        chart=breakdown.chart,
        roller_rank=breakdown.roller_rank,
        target_rank=breakdown.target_rank,
        rank_difference=breakdown.rank_difference,
        trait_points=breakdown.trait_points,
        aspect_bonus=breakdown.aspect_bonus,
        total_points=breakdown.total_points,
        specialization_points=breakdown.specialization_points,
        capability_points=breakdown.capability_points,
        level_points=breakdown.level_points,
        effective_roll=effective_roll,
        standing=breakdown.standing,
    )


def _aspect_match_weights(
    character: "ObjectDB",
    check_type: "CheckType",
) -> list[Decimal]:
    """Each check-aspect weight x path-aspect weight where the character's Path matches.

    1. Get character's most recent path from CharacterPathHistory (ordered by -selected_at)
    2. Get PathAspect weights for that path
    3. For each CheckTypeAspect, find matching PathAspect weight
    4. One product (check weight x path weight) per matching aspect

    Empty when the character has no Path history, the path has no aspects, or none match.
    """
    latest_history = (
        # pk filter: callers pass the ObjectDB; the FK targets CharacterSheet (PK-shared).
        CharacterPathHistory.objects.filter(character_id=character.pk)
        .select_related("path")
        .order_by("-selected_at")
        .first()
    )
    if not latest_history:
        return []

    path = latest_history.path

    path_aspects = {
        pa.aspect_id: pa.weight
        for pa in PathAspect.objects.filter(character_path=path).select_related("aspect")
    }
    if not path_aspects:
        return []

    weights: list[Decimal] = []
    for check_aspect in check_type.cached_aspect_rows:
        path_weight = path_aspects.get(check_aspect.aspect_id, 0)
        if path_weight:
            weights.append(check_aspect.weight * path_weight)
    return weights


def _calculate_aspect_bonus(
    character: "ObjectDB",
    check_type: "CheckType",
    level: int,
) -> int:
    """The aspect-match term for the character's most recent path, sized at ``level`` (#5093).

    Each matching aspect's weight product (``_aspect_match_weights``) is a share of one
    level's width at ``level``, like a modifier's size fraction. The best match counts in
    full, plus the average of the other matches (#4775, owner's rule of 2026-10-27), rounded
    half up once: staff list every aspect that plausibly applies to a check, and a character
    who matches several gets more than one match but never the sum of all. A match worth
    nothing is not averaged in, and a weak extra match may lower the average. The acting
    side reads it at the roller's level, and the opposing side reads it at the defender's
    (``level_opposition``): one sizing for both. 0 below level 1 and on a database whose CHECK
    baselines are too few to give a width (fewer than two rows).
    """
    weights = _aspect_match_weights(character, check_type)
    if not weights or level < 1:
        return 0
    table = load_baselines()
    if len(table.levels) < _MIN_BASELINE_ROWS_FOR_WIDTH:
        return 0
    width = table.width(level)
    shares = sorted((weight * width for weight in weights if weight), reverse=True)
    if not shares:
        return 0
    best, others = shares[0], shares[1:]
    if others:
        best += sum(others) / len(others)
    return round_half_up(best)


def _calculate_trait_points(
    handler: "TraitHandler",
    check_type: "CheckType",
    *,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> int:
    """Calculate weighted trait points for a check type.

    For each CheckTypeTrait, multiply raw trait value by weight (truncated to int),
    then convert the weighted value to points via PointConversionRange, and sum.

    When ``stat_override`` is set (#2757), the roll's one stat is skipped and the
    override stat's value is substituted in its place, at that stat's own weight, so
    authored stat weighting is preserved regardless of which stat is selected. The
    roll's stat is a STAT-type CheckTypeTrait row or a STAT-type term in
    ``extra_traits`` (#5394: the magic check carries its Path's stat as a term).
    A roll with no stat takes the override as its only stat at weight 1.0.
    SKILL-type traits always contribute. ``None`` (the default) is
    byte-identical to the pre-#2757 behavior. A roll with 2+ stats, counting rows
    and terms together, logs a warning and ignores the override (the substitution
    would lose a stat). An ``int`` (0-10, #2879) blends strength/agility at that
    strength weight instead of naming a single trait — see
    :func:`_calculate_trait_points_with_override`.

    ``extra_traits`` (#4450) are call-time terms scored like extra rows: the same
    value x weight conversion, added after the check type's own rows. A trait that is
    both on the check type and a term is counted twice, by design. A STAT-type term
    that an override replaces adds nothing of its own.
    """
    check_type_traits = check_type.cached_trait_rows

    if stat_override is not None:
        overridden = _calculate_trait_points_with_override(
            handler, check_type, check_type_traits, stat_override, extra_traits=extra_traits
        )
        if overridden is not None:
            return overridden
        # stat_count > 1: warning already logged, fall through to default.

    # Default path: stat_override is None or was ignored — byte-identical to pre-#2757.
    return sum(_weighted_trait_points(handler, ct_trait) for ct_trait in check_type_traits) + sum(
        _weighted_trait_points(handler, term) for term in extra_traits
    )


def _weighted_trait_points(handler: "TraitHandler", ct_trait) -> int:
    """One term's contribution: raw value x weight, converted to points.

    ``ct_trait`` is anything with ``.trait`` and ``.weight``: a ``CheckTypeTrait`` row or
    an :class:`~world.checks.types.ExtraTraitTerm`.
    """
    trait = cast(Trait, ct_trait.trait)
    trait_value = handler.get_trait_value(cast(str, trait.name))
    if trait_value <= 0:
        return 0
    weighted_value = int(trait_value * ct_trait.weight)
    if weighted_value <= 0:
        return 0
    return PointConversionRange.calculate_points(trait.trait_type, weighted_value)


def _is_stat_term(ct_trait) -> bool:
    """Whether a ``CheckTypeTrait`` row or an ``ExtraTraitTerm`` carries a STAT-type trait."""
    return cast(Trait, ct_trait.trait).trait_type == TraitType.STAT


def _stat_trait_count_and_weight(
    check_type_traits,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> tuple[int, Decimal]:
    """How many stats the roll has, and the first one's weight (1.0 if none).

    A stat is a STAT-type row on the check type or a STAT-type term in ``extra_traits``
    (#5394). Rows are read before terms, and a term's weight is its own. With no terms
    the answer is the check type's rows alone.
    """
    stat_weight: Decimal = Decimal("1.0")
    stat_count = 0
    for ct_trait in (*check_type_traits, *extra_traits):
        if _is_stat_term(ct_trait):
            stat_count += 1
            if stat_count == 1:
                stat_weight = ct_trait.weight
    return stat_count, stat_weight


def _override_stat_value(handler: "TraitHandler", stat_override: str | int) -> Decimal:
    """The value substituted for the check's STAT trait.

    An ``int`` (0-10, #2879) is a weighted strength/agility blend where the int
    is strength's share in tenths; a ``str`` names a single stat outright.
    """
    if not isinstance(stat_override, int):
        return handler.get_trait_value(stat_override)
    strength_value = handler.get_trait_value(PrimaryStat.STRENGTH.value)
    agility_value = handler.get_trait_value(PrimaryStat.AGILITY.value)
    return (strength_value * stat_override + agility_value * (10 - stat_override)) / Decimal(10)


def _calculate_trait_points_with_override(
    handler: "TraitHandler",
    check_type: "CheckType",
    check_type_traits,
    stat_override: str | int,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> int | None:
    """Compute trait points when a stat_override is active (#2757).

    Returns the substituted total, or ``None`` when the override should be
    ignored (the roll has 2+ stats — the substitution would lose
    a stat). In the latter case a warning is logged and the caller falls
    through to the default path. An ``int`` (0-10, #2879) blends
    ``"strength"``/``"agility"`` at that strength weight instead of naming a
    single trait via the ``str`` path.

    The roll's stats are the check type's STAT-type rows plus the STAT-type terms in
    ``extra_traits`` (#5394), so the override replaces the magic check's Path stat,
    which arrives as a term, the same way it replaces a row. The returned total
    counts every non-STAT row and every non-STAT term; the replaced stat, row or
    term, adds nothing of its own. With no terms the total is the rows' alone.
    """
    # Count the roll's stats and borrow the first one's weight for the override.
    stat_count, stat_weight = _stat_trait_count_and_weight(check_type_traits, extra_traits)

    if stat_count > 1:
        logger.warning(
            "stat_override=%r passed for check %r with %d STAT-type traits "
            "(rows plus call-time terms) — override ignored (would lose a stat).",
            stat_override,
            check_type.name,
            stat_count,
        )
        return None

    total = 0
    # Substitute the override stat (borrowed weight if the roll had a stat,
    # or weight 1.0 if it had none).
    override_value = _override_stat_value(handler, stat_override)
    if override_value > 0:
        weighted_value = int(override_value * stat_weight)
        if weighted_value > 0:
            total += PointConversionRange.calculate_points(TraitType.STAT, weighted_value)
    # Add every non-STAT (SKILL) trait: the check's own rows, then the call-time terms.
    total += sum(
        _weighted_trait_points(handler, ct_trait)
        for ct_trait in (*check_type_traits, *extra_traits)
        if not _is_stat_term(ct_trait)
    )
    return total


def _calculate_specialization_points(
    character: "ObjectDB",
    check_type: "CheckType",
    runtime_specialization: "Specialization | None" = None,
) -> int:
    """Calculate weighted specialization points for a check (#1688).

    The third leg of stat + skill + **specialization**: each ``CheckTypeSpecialization`` on the
    check (plus an optional ``runtime_specialization`` chosen at call time, e.g. which Performance
    art) adds its owner's value. A character who doesn't own the spec contributes 0 (so a
    non-specialist simply rolls stat + skill). Specialization values scale like skills, so they
    convert through the same ``PointConversionRange`` as a SKILL trait.

    The runtime branch applies no weight **by design** (#2894): a spec is fully
    additive with its skill (Apostate: 50 skill + 50 spec ≡ 100 skill), i.e.
    weight 1.0 — which is also ``CheckTypeSpecialization.weight``'s default, so
    authored and runtime paths agree unless a check author deliberately tunes a
    row's weight.
    """
    from world.skills.services import get_specialization_value  # noqa: PLC0415 — avoid app cycle

    total = 0
    seen: set[int] = set()
    for ct_spec in check_type.cached_specialization_rows:
        spec = ct_spec.specialization
        seen.add(spec.pk)
        value = get_specialization_value(character, spec)
        if value > 0:
            weighted_value = int(value * ct_spec.weight)
            if weighted_value > 0:
                total += PointConversionRange.calculate_points(TraitType.SKILL, weighted_value)

    if runtime_specialization is not None and runtime_specialization.pk not in seen:
        value = get_specialization_value(character, runtime_specialization)
        if value > 0:
            total += PointConversionRange.calculate_points(TraitType.SKILL, value)

    return total


def _capability_point_allocation(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    capability_modifiers: list["CheckTypeCapabilityModifier"],
    *,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> tuple[int, list[int]]:
    """Shared capability arithmetic (#2505) — the ONLY place either caller computes it.

    Both the rolled total (``_calculate_capability_points``) and the recorded
    provenance (``_capability_contributions``) must agree, so they share this one
    helper instead of each re-deriving the math (a prior version truncated
    per-row in the provenance path, which could diverge from the roll path's
    single truncation — see #2505 review fix).

    1. Raw per-row products: ``weight * capability_points_from_innate`` (Decimal), where
       the points are ``levels_to_points(level - innate_level, holder_level=<the
       character's level>)`` (#5350). Scoring DEVIATION from the innate level (#2704, D3)
       rather than the raw value means an unimpaired character contributes exactly 0, so
       authoring a capability onto many check types inflates none of them; impairment goes
       negative and superhuman capacity goes positive, each walking the authored CHECK rows
       (a one-level penalty is one step down the curve, not a flat number of points).
    2. ``truncated_total = int(sum(raw_products))`` — truncated toward zero ONCE,
       matching ``CheckTypeCapabilityModifier.weight``'s help_text.
    3. The truncated total is allocated back across rows by **largest remainder**:
       floor each row's raw product toward zero, then distribute the leftover
       units (``truncated_total - sum(floors)``) to the rows with the largest
       fractional remainder, breaking ties by capability name for determinism.
       This guarantees per-row allocated ints sum EXACTLY to ``truncated_total``.

    **``action_ctx`` (#2708 Task 8):** the check_type's own authored
    ``CheckTypeTrait`` rows are genuinely "the traits in scope for this check" — the
    same read ``world.scenes.action_services._charge_social_pull`` already does to
    populate ``involved_traits`` on the ``PullActionContext`` it builds for a thread
    pull tied to a social check. Passing them through here lets a
    TRAIT-kind thread whose trait backs THIS check demonstrate ambient activation
    (see ``get_effective_capability_value``'s docstring on the TRAIT-stays-dark
    default) instead of silently missing out just because this read has no explicit
    action attached. The trait rows are the check type's cached ones.
    Call-time ``extra_traits`` (#4450) are in scope for the roll too, so their trait ids
    are appended (once each) to ``involved_traits``.

    Returns:
        ``(truncated_total, allocated)`` where ``allocated`` is a list of ints in
        the same order as ``capability_modifiers``. Callers filter zero entries
        AFTER allocation (not before — a row can be nonzero pre-allocation and
        land on zero, or vice versa).
    """
    from world.conditions.services import capability_points_from_innate  # noqa: PLC0415
    from world.magic.types.pull import PullActionContext  # noqa: PLC0415

    trait_ids = [row.trait_id for row in check_type.cached_trait_rows]
    involved_traits = tuple(dict.fromkeys([*trait_ids, *(term.trait.pk for term in extra_traits)]))
    action_ctx = PullActionContext(involved_traits=involved_traits)

    raw_products: list[Decimal] = [
        row.weight
        * capability_points_from_innate(character_sheet, row.capability, action_ctx=action_ctx)
        for row in capability_modifiers
    ]
    truncated_total = int(sum(raw_products)) if raw_products else 0

    floors = [int(product) for product in raw_products]
    leftover = truncated_total - sum(floors)

    if leftover != 0:
        step = 1 if leftover > 0 else -1

        def _remainder_key(i: int) -> tuple[Decimal, str]:
            remainder = abs(raw_products[i] - floors[i])
            return (-remainder, capability_modifiers[i].capability.name)

        order = sorted(range(len(capability_modifiers)), key=_remainder_key)
        for i in order[: abs(leftover)]:
            floors[i] += step

    return truncated_total, floors


def _calculate_capability_points(
    character: "ObjectDB",
    check_type: "CheckType",
    *,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> int:
    """Weighted capability contribution from authored CheckTypeCapabilityModifier rows (#2505).

    Curated gate: only (check_type, capability) pairs an author has explicitly linked can
    ever move points — a character's raw capability value (however large) has zero effect
    on a check_type with no authored row for it. When there are no authored rows this
    returns 0 without ever calling the capability oracle (no pointless queries).

    Per row: weight x ``capability_points_from_innate(sheet, capability)`` — the levels the
    capability stands above or below its innate level, as check points from the
    character's own level (#2704, D3; #5350), not the raw agency-oracle value, so an
    unimpaired character contributes exactly 0. Summed across rows, then truncated toward zero
    ONCE via ``_capability_point_allocation`` (matches CheckTypeCapabilityModifier.weight's
    help_text), analogous to how trait/aspect points truncate.

    A character with no CharacterSheet (``sheet_data``) contributes 0 and never raises —
    mirrors the guard in ``get_rollmod``.
    """
    capability_modifiers = list(check_type.cached_capability_rows)
    if not capability_modifiers:
        return 0

    try:
        character_sheet = character.sheet_data  # type: ignore[attr-defined] — ObjectDB typeclass extension
    except (ObjectDoesNotExist, AttributeError):
        return 0

    total, _allocated = _capability_point_allocation(
        character_sheet, check_type, capability_modifiers, extra_traits=extra_traits
    )
    return total


def get_rollmod(character: "ObjectDB") -> int:
    """
    Sum character.sheet_data.rollmod + character.account.player_data.rollmod.

    Uses try/except for missing relations, defaults to 0.
    """
    total = 0

    try:
        sheet_data = character.sheet_data  # type: ignore[attr-defined] — ObjectDB typeclass extension
        total += sheet_data.rollmod
    except (ObjectDoesNotExist, AttributeError):
        pass

    try:
        account = character.account  # type: ignore[attr-defined] — ObjectDB typeclass extension
        if account:
            player_data = account.player_data
            total += player_data.rollmod
    except (ObjectDoesNotExist, AttributeError):
        pass

    return total


def level_opposition(
    check_type: "CheckType",
    *,
    level: int,
    character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
) -> int:
    """Difficulty an opposing NPC of *level* adds to *check_type* (#2707, #5093).

    The PASSIVE half of opposed checks — what a defender contributes when they
    are not actively resisting with a defence check of their own. An NPC has a level and
    no points of its own, so its difficulty is its level's strength, which is exactly where
    rank N starts: a level-N character with ordinary skills meets a level-N NPC on the even
    chart. Three terms:

    * ``level_baseline(level)`` plus the level's tier jump (``tier_bonus``, #5093) — always.
      This is what makes a level 1 attacker's swing at a level 5 defender land as it should,
      on checks with no authored defensive content at all. 0 at level 0 and on a database
      with no baseline rows.
    * ``_calculate_aspect_bonus(character, check_type, level)`` — the acting check's aspects
      scored against the DEFENDER's Path, so what you are trying to do to them is harder when
      it is their wheelhouse, sized as a modifier at *level*. Skipped entirely when
      *character* is None (an ephemeral NPC with no sheet), which contributes the baseline
      alone rather than raising.
    * ``opponent_condition_opposition(character, check_type)`` (#3384) — the
      defender's own active ``ConditionCheckModifier`` rows, read directly off
      its ObjectDB (no ``CharacterSheet`` required, so an ephemeral
      ``CombatOpponent`` is covered), each at its derived value at the level the condition was
      applied at. Summed as-authored, no sign flip: a penalty condition LOWERS the total, so a
      debuffed opponent acts as an opponent of a lower level and presents less difficulty to
      whoever is acting against it. Skipped entirely when *character* is None.

    A PLAYER CHARACTER who is the obstacle does not come through here: she counts as her full
    check total, ``compute_obstacle_rating``.

    Deliberately EXCLUSIVE with :func:`compute_resist_increment`: an active
    resistance rating already contains the defender's level points, so a call
    site uses one or the other, never both. Callers ADD the result to any
    authored difficulty (a lock's rating, a ward's barrier strength) rather than
    replacing it.
    """
    total = level_strength(level)
    if character is not None:
        total += _calculate_aspect_bonus(character, check_type, level)
        from world.conditions.services import opponent_condition_opposition  # noqa: PLC0415

        total += opponent_condition_opposition(character, check_type, level=level)
    return total


def compute_obstacle_rating(
    character: "ObjectDB",
    check_type: "CheckType",
    *,
    extra_modifiers: int = 0,
    level_override: int | None = None,
    stat_override: str | int | None = None,
) -> int:
    """What a character who is the obstacle counts for on *check_type*, her full total (#5093).

    A PLAYER character who opposes a check (a concealed cast, a held condition, a resisted
    social move) is not a level: she counts as everything she would bring to a roll on the
    check. That is :func:`compute_check_rating` plus every modifier she carries on it, gathered
    through the seam a modifier-aware roll uses and counted once (``extra_modifiers_total``
    leaves out what the rating already holds). Nothing is rolled, spent or announced. Clamped to
    0 or more: an obstacle never lowers the difficulty. A player character is a character with
    a sheet for whom ``world.roster.services.activity.is_player_character`` holds (held by an
    account, or puppeted; never a story NPC).

    Every other obstacle is an NPC, whether it has no sheet (an ephemeral ``CombatOpponent``, a
    mook, a plain object) or has one (a named or story NPC, a mission opposition sheet): an NPC
    has a level and no points of its own, so it counts as its level's baseline through
    :func:`level_opposition`, at *level_override* or its own class level, with its active
    conditions and any opposing aspect match. That keeps an NPC's social resistance the same
    size as its passive opposition to an attack, and keeps a mission CONTEST's opposition a
    level only (ADR-0265).

    ``extra_modifiers`` is added to her carried modifiers (:func:`compute_resist_increment`
    passes an effort modifier). ``level_override`` and ``stat_override`` are forwarded to
    ``compute_check_rating`` unchanged (a player character only). Exclusive with
    :func:`level_opposition` for a player character, which would count her level a second time.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    sheet = _sheet_or_none(character)
    if sheet is None or not is_player_character(sheet):
        level = (
            level_override if level_override is not None else get_character_path_level(character)
        )
        npc_total = level_opposition(check_type, level=level, character=character)
        return max(0, npc_total + extra_modifiers)
    modifier = (
        extra_modifiers
        + collect_check_modifiers(sheet, check_type, skip_fashion=True).extra_modifiers_total
    )
    rating = compute_check_rating(
        character,
        check_type,
        extra_modifiers=modifier,
        level_override=level_override,
        stat_override=stat_override,
    )
    return max(0, rating)


def compute_resist_increment(
    defender_character: "ObjectDB",
    resist_effort_level: str,
    *,
    level_override: int | None = None,
    stat_override: str | int | None = None,
    award_development: bool = False,
) -> int:
    """Compute how much a defender's active resistance raises difficulty.

    Resolves the Composure CheckType by name (category-agnostic) and returns the
    defender's FULL pre-roll rating on it (trait, specialization, aspect, and
    capability points) plus the effort-level modifier, plus every modifier the defender
    carries on a Composure roll. Result is clamped to ≥ 0 — resistance never lowers the
    attacker's difficulty.

    The carried modifiers (#4720, ADR-4720): ``collect_check_modifiers`` for the Composure
    check, summed as ``extra_modifiers_total`` (capability points already ride the rating,
    #4453) and tapered by the check lane like any roll. So a defender resists with what
    they would bring to a Composure roll: a ``poise`` modifier raises it, a condition's
    Composure penalty lowers it. Left out: scene check modifiers and the fashion bonus,
    which need a scene this function is not given. A once-only condition counts while
    held and is never spent here; only a real roll spends one. A defender who is not a player
    character (an ephemeral ``CombatOpponent``, a named or story NPC) resists as its level's
    baseline plus effort (``compute_obstacle_rating``), the same size as its passive
    opposition. A staff roll modifier (``get_rollmod``) is not counted: it shifts the dice of a
    roll, and there is none here.

    Perk points remain 0 here: this function has no ``situation_ctx`` parameter, so
    ``_situational_perk_check_bonus`` short-circuits before firing — deliberately,
    since it has the side effect of announcing perk firings, and a difficulty
    computation must never announce anything (mirrors
    :func:`preview_check_difficulty`'s docstring below).

    #2707 gap 1: this used to sum only weighted Composure trait points, silently
    dropping the specialization, aspect, and capability points that a defender's
    Composure check would otherwise carry — a defender's Path, owned specializations,
    and capabilities were structurally inert here. Routing through
    :func:`compute_check_rating` closes that gap (perk points stay out, per the
    paragraph above — routing does NOT close that part); it also means the defender's level
    points already ride this rating, so callers must use this OR :func:`level_opposition`,
    never both (see that function's docstring).

    ``level_override`` (whole-branch-review fix, #2707): forwarded to
    :func:`compute_check_rating`/``_compute_check_breakdown`` unchanged. ``None`` (the
    default) is byte-identical to before — level comes from ``defender_character``'s own
    ``CharacterClassLevel`` rows. A value SUBSTITUTES for that resolved level rather than
    adding to it. Exists for a ``CombatOpponent``: it carries its own authored ``level``
    field, which is not reachable through its ``objectdb``'s class-level rows (an
    ephemeral NPC has none, so without this override the level always floored at 1) — a
    call site passes ``level_override=opponent.level`` so the opponent's morale is
    exactly as sturdy as its authored level says, matching how its offense already
    opposes checks (``level_opposition``/the three combat sites wired to it).

    The ephemeral NPC is the case that was BROKEN, but the override is not scoped to
    it: combat's ``_social_combat_difficulty`` (through ``social_target_difficulty``) passes
    ``level_override`` for EVERY opponent, so a persona-backed
    opponent's own ``CharacterClassLevel`` rows are inert on this path
    too — ``CombatOpponent.level`` is the single authority for how sturdy an opponent
    is, on offense and defense alike. That is deliberate, and today it is also
    unobservable: the persona-backed constructors (``duels._make_mirror``,
    ``cast_seed``) both stamp ``level=effective_combat_level(sheet)``, so the authored
    level already equals the mirrored character's own. A future constructor that
    stamped something else would diverge here by design, not by accident.

    ``award_development`` (#3066): when True, awards check-based development points
    to *defender_character* for this Composure use via the same
    ``_award_check_development`` chokepoint ``perform_check`` uses internally —
    #3039's intent covers both sides of an opposed check, so a resister who commits
    an effort level earns dev points for it exactly like the roller does. Defaults
    ``False`` (byte-identical to before #3066): this function has no dice roll of
    its own (ADR-0019 keeps the one roll inside ``perform_check``/``resolve_challenge``),
    so nothing here doubles the roll bonus either way — the ``modifier`` fold above
    remains the only place the effort bonus reaches this rating, since
    ``compute_check_rating`` takes no ``effort_level`` of its own. Pass ``True`` only
    from a call site that also charges the defender real resist fatigue for a
    player-*declared* effort (the two scene call sites,
    ``_compute_difficulty_override_for_primary`` /
    ``_compute_target_difficulty_override``). NOT
    the no-development callers: combat's ``_social_combat_difficulty``, standoffs (both
    through ``social_target_difficulty``, which returns a ``SocialDifficulty``, not an
    int) and the scenes' NPC passive resist (``_npc_passive_resist_increment``). Their
    ``"medium"`` effort is a hardcoded passive-resistance band, not a real choice;
    awarding DP there would be phantom accrual for an opponent (sometimes a
    persona-backed PC mirror) or an NPC who spent nothing.

    Args:
        defender_character: The character resisting the social action.
        resist_effort_level: An EffortLevel string value (e.g. ``"high"``).
        level_override: When set, substitutes for the defender's resolved level.
        award_development: When True, also awards the defender check-based
            development points for this Composure use. See above.

    Returns:
        Non-negative integer representing the difficulty increment from resistance.
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.fatigue.services import effort_check_modifier  # noqa: PLC0415 - imports us

    composure_check_type = CheckType.objects.filter(name="Composure", is_active=True).first()
    if composure_check_type is None:
        return 0

    # Everything the defender carries on a Composure roll counts toward how hard they are
    # to sway (#4720): Poise, a condition, a worn item. Gathered through
    # the same seam a modifier-aware roll uses; nothing is rolled, spent or announced.
    rating = compute_obstacle_rating(
        defender_character,
        composure_check_type,
        extra_modifiers=effort_check_modifier(resist_effort_level),
        level_override=level_override,
        stat_override=stat_override,
    )
    if award_development:
        _award_check_development(defender_character, composure_check_type, resist_effort_level)
    return rating


def preview_check_difficulty(  # noqa: PLR0913 - keyword-only check params mirror perform_check
    character: "ObjectDB",
    check_type: "CheckType",
    target_difficulty: int = 0,
    extra_modifiers: int = 0,
    *,
    stat_override: str | int | None = None,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> int:
    """
    Preview the rank difference for a check without rolling.

    Returns the rank difference (positive = character is stronger, negative = weaker).
    Routes through :func:`_compute_check_breakdown`, the single source of the check's
    point math (#2707) — this used to re-derive trait + aspect points only, silently
    omitting specialization, capability, and (before #2707) level points. Those three
    now arrive with everything else the breakdown computes. Perk points remain 0 here:
    this function has no ``situation_ctx`` parameter, so ``_situational_perk_check_bonus``
    short-circuits before firing — deliberately, since it has the side effect of
    announcing perk firings and a preview must never announce anything.

    Graded on the full totals, modifiers included (#4723): a big enough buff lifts the
    difference off an impossible chart, so the Impossible label describes the odds at the
    current total.
    """
    breakdown = _compute_check_breakdown(
        character,
        check_type,
        target_difficulty=target_difficulty,
        extra_modifiers=extra_modifiers,
        effort_level=None,
        fatigue_penalty=0,
        specialization=None,
        stat_override=stat_override,
        extra_traits=extra_traits,
    )
    return breakdown.rank_difference


def chart_has_success_outcomes(rank_difference: int) -> bool:
    """Check if the ResultChart for this rank difference has any success outcomes."""
    chart = ResultChart.get_chart_for_difference(rank_difference)
    if chart is None:
        return False
    return ResultChartOutcome.objects.filter(
        chart=chart,
        outcome__success_level__gt=0,
    ).exists()


def _require_one_outcome_source(
    *,
    combat_interaction: "Interaction | None",
    challenge_record: "CharacterChallengeRecord | None",
    action_interaction: "Interaction | None",
) -> None:
    """Raise ValueError unless exactly one outcome source is given."""
    sources = {
        "combat_interaction": combat_interaction,
        "challenge_record": challenge_record,
        "action_interaction": action_interaction,
    }
    populated = [name for name, value in sources.items() if value is not None]
    if len(populated) != 1:
        raise ValueError(
            "record_consequence_outcome requires exactly one source; got "
            + (", ".join(populated) if populated else "none")
            + "."
        )


def _current_combat_round(combat_interaction: "Interaction") -> int | None:
    """The round of the encounter in ``combat_interaction``'s scene, as it stands now.

    The round only advances in ``begin_declaration_phase``, never while a round resolves,
    so a writer during resolution reads the round it ran in (#4884).
    """
    from world.combat.models import CombatEncounter  # noqa: PLC0415

    return (
        CombatEncounter.objects.filter(scene_id=combat_interaction.scene_id)
        .order_by("-pk")
        .values_list("round_number", flat=True)
        .first()
    )


def _apply_roll_snapshot(outcome: ConsequenceOutcome, snapshot: "RollSnapshot | None") -> None:
    """Copy what a breakdown names onto the unsaved ``outcome`` (#4858, #4884).

    Empty labels are stored as null, so a column says "not recorded" one way only.
    """
    if snapshot is None:
        return
    outcome.weapon_label = snapshot.weapon_label or None
    outcome.weapon_kind = snapshot.weapon_kind or None
    outcome.stat_label = snapshot.stat_label or None
    outcome.style_name = snapshot.style_name or None
    outcome.style_skill_rating = snapshot.style_skill_rating
    outcome.style_lapse_note = snapshot.style_lapse_note or None
    outcome.stat_from_style = snapshot.stat_from_style
    outcome.against_label = snapshot.against_label or None
    outcome.armor_share_tenths = snapshot.armor_share_tenths


def recorded_rank_gap(check_result: CheckResult | None) -> int | None:
    """The rank gap a roll stores: the result's whole difference when it rolled on a chart."""
    if check_result is None or check_result.chart is None:
        return None
    return check_result.rank_difference


def roll_face(
    character_sheet: "CharacterSheet", interaction: "Interaction | None"
) -> "Persona | None":
    """The face ``character_sheet`` rolls under on ``interaction``, read at the time of asking.

    The Interaction's writer persona when its sheet is the roller's, else a persona the
    Interaction targets that is the roller's, else the face the roller presents now (a
    narrator's row names neither). None for a sheet with no persona. A roll being recorded or
    delivered asks this once; a stored roll keeps the answer.
    """
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    if interaction is not None:
        if interaction.persona.character_sheet_id == character_sheet.pk:
            return interaction.persona
        own = next(
            (
                face
                for face in interaction.cached_target_personas
                if face.character_sheet_id == character_sheet.pk
            ),
            None,
        )
        if own is not None:
            return own
    try:
        return active_persona_for_sheet(character_sheet)
    except Persona.DoesNotExist:
        return None


def record_consequence_outcome(  # noqa: PLR0913 - consequence resolution needs all context fields
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    pool,  # actions.ConsequencePool | None — no TYPE_CHECKING import to avoid cross-app cycle
    selected_consequence: "Consequence | None",
    breakdown: ModifierBreakdown,
    *,
    combat_interaction: "Interaction | None" = None,
    challenge_record: "CharacterChallengeRecord | None" = None,
    action_interaction: "Interaction | None" = None,
    summary: str = "",
    skill_rating: int | None = None,
    snapshot: "RollSnapshot | None" = None,
    combat_round: int | None = None,
    combat_roll_kind: str | None = None,
    check_result: CheckResult | None = None,
    is_cast: bool = False,
) -> ConsequenceOutcome:
    """Persist one consequence-resolution event as a ConsequenceOutcome + modifier rows.

    Exactly one of ``combat_interaction`` / ``challenge_record`` /
    ``action_interaction`` must be provided; ValueError is raised before any DB
    write if the constraint would be violated.

    ``combat_interaction_timestamp`` is derived from ``combat_interaction.timestamp``
    (the same attribute CombatRoundAction.interaction_timestamp is denormalized from)
    and is populated atomically with the FK, as required by the composite FK
    constraint on the range-partitioned arxii_interaction table.

    Modifier rows are bulk-created in a single query (no per-row saves).

    An Interaction that is never stored (``Interaction.is_unstored``, an ephemeral scene's)
    is not linked: the row keeps the timestamp and the roll, stores no ``summary``, and is
    added to the Interaction's cached rolls so its check line is pushed with it.

    Args:
        character_sheet: The CharacterSheet of the resolving character.
        check_type: The CheckType that was resolved.
        pool: The actions.ConsequencePool the roulette ran against.
        selected_consequence: The Consequence that was selected (may be None if no
            consequence was triggered).
        breakdown: ModifierBreakdown snapshot at resolution time — its total and
            individual contributions are persisted.
        combat_interaction: Interaction created for the combat resolution.
            Mutually exclusive with challenge_record.
        challenge_record: CharacterChallengeRecord this resolved against.
            Mutually exclusive with the interaction sources.
        action_interaction: Interaction created for a template-driven action
            resolution outside combat. Mutually exclusive with the other sources.
        summary: Optional human-readable summary string.
        skill_rating: The character's rating in the check's skill at roll time (#4858),
            kept so a breakdown shows what was rolled; None records none.
        snapshot: What a breakdown names, kept at roll time (#4858): the weapon, its kind
            and the stat, and the combat style (#4884). None records none.
        combat_round: The encounter round a combat roll was made in (#4884). None with a
            ``combat_interaction`` reads it from the scene's encounter: the round only
            advances in ``begin_declaration_phase``, never while a round resolves, so
            every combat writer (survivability, flee, aftermath) reads the round it ran
            in.
        combat_roll_kind: ``CombatRollKind`` for a roll laid out as rows (a Strike's hit
            or damage roll, a defense roll); None for any other.
        check_result: The rolled result this event records. When given, the row stores its
            rank gap (None when the result has no chart) and its outcome. None stores
            neither.
        is_cast: True for a cast's own roll, whose caller tells the spectacle to those who
            noticed the cast (#5618): this function then kindles nobody. Otherwise an
            extreme botch or an unlikely critical success kindles those the Interaction
            reaches. A ``challenge_record`` source prints no line, so it kindles nobody.

    Returns:
        The newly created ConsequenceOutcome instance.

    Raises:
        ValueError: If neither or both of combat_interaction/challenge_record are provided.
    """
    _require_one_outcome_source(
        combat_interaction=combat_interaction,
        challenge_record=challenge_record,
        action_interaction=action_interaction,
    )
    source = combat_interaction or action_interaction
    # An ephemeral scene's row is never stored: the roll keeps its numbers, no text, and no
    # link, and rides the row in memory so its check line is pushed with it.
    unstored = source is not None and source.is_unstored
    if combat_round is None and combat_interaction is not None:
        combat_round = _current_combat_round(combat_interaction)
    outcome = ConsequenceOutcome(
        character=character_sheet,
        roller_persona=roll_face(character_sheet, source),
        combat_round=combat_round,
        combat_roll_kind=combat_roll_kind,
        check_type=check_type,
        pool=pool,
        selected_consequence=selected_consequence,
        modifier_total=breakdown.total,
        rank_gap=recorded_rank_gap(check_result),
        outcome=check_result.outcome if check_result is not None else None,
        summary="" if unstored else summary,
        skill_rating=skill_rating,
        combat_interaction=None if unstored else combat_interaction,
        combat_interaction_timestamp=(
            combat_interaction.timestamp if combat_interaction is not None else None
        ),
        challenge_record=challenge_record,
        action_interaction=None if unstored else action_interaction,
        action_interaction_timestamp=(
            action_interaction.timestamp if action_interaction is not None else None
        ),
    )
    _apply_roll_snapshot(outcome, snapshot)
    outcome.save(force_insert=True)

    if breakdown.contributions:
        # #4594: each row records what its contribution counted for after the light taper,
        # so the rows sum exactly to modifier_total (an untapered row is its full value).
        ConsequenceOutcomeModifier.objects.bulk_create(
            [
                ConsequenceOutcomeModifier(
                    outcome=outcome,
                    source_kind=contribution.source_kind,
                    source_label=contribution.source_label,
                    value=counted,
                    size=contribution.size,
                )
                for contribution, counted in zip(
                    breakdown.contributions, breakdown.counted_values(), strict=True
                )
            ]
        )

    if unstored and combat_interaction is not None:
        combat_interaction.cached_combat_check_outcomes = [
            *combat_interaction.cached_combat_check_outcomes,
            outcome,
        ]
    elif unstored and action_interaction is not None:
        action_interaction.cached_action_check_outcomes = [
            *action_interaction.cached_action_check_outcomes,
            outcome,
        ]

    _kindle_onlookers(source, character_sheet, check_result, is_cast=is_cast)
    return outcome


def _kindle_onlookers(
    source: "Interaction | None",
    character_sheet: "CharacterSheet",
    check_result: CheckResult | None,
    *,
    is_cast: bool,
) -> None:
    """Kindle those ``source`` reaches for a spectacular roll (#5618); a cast tells its own."""
    if is_cast or source is None or check_result is None:
        return
    from world.magic.services.kindling_moments import (  # noqa: PLC0415
        kindle_roll_spectacle,
        roll_onlookers,
    )

    kindle_roll_spectacle(partial(roll_onlookers, source, character_sheet), check_result)


def collect_check_modifiers(  # noqa: PLR0913 - keyword-only check params mirror perform_check
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    *,
    scene: "Scene | None" = None,
    extra_contributions: list[ModifierContribution] | None = None,
    skip_fashion: bool = False,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
    active_conditions: "Sequence[ConditionInstance] | None" = None,
    item_modifiers: "Sequence[ItemCheckModifier] | None" = None,
    tapers: "Mapping[str, TaperRule] | None" = None,
) -> ModifierBreakdown:
    """Aggregate all modifier contributions for a check into a ModifierBreakdown.

    This is the central seam that Phase 1 funnels through.

    Args:
        character_sheet: The CharacterSheet of the character making the check.
            The ObjectDB character is derived via ``character_sheet.character``
            for callers (like get_rollmod) that still operate on ObjectDB.
        check_type: The CheckType being resolved.
        scene: Optional Scene whose surroundings may modify this check.
            When provided, any SceneCheckModifier rows for (scene, check_type)
            are folded in as SCENE contributions.  Pass None when checks are
            performed outside an active scene.
        extra_contributions: Caller-supplied, already-labeled contributions
            (e.g. combat strain/affinity tilt, effort) to fold into the same
            breakdown so every check honors every modifier source through one
            seam.  Appended AFTER the gathered condition/rollmod/scene
            contributions to keep ordering stable.  Pass None when there are none.
        extra_traits: (#4450) call-time skill terms; their trait ids join the
            capability rows' ``involved_traits`` so the CAPABILITY contributions
            match what the roll path scores.
        active_conditions: The character's active condition instances when the caller
            already holds them (the encounter read does), so they are not read again.
            See ``world.conditions.services._check_modifier_for_target``.
        item_modifiers: The worn items' modifiers on this check type when the caller
            already holds them (``equipped_item_check_modifiers`` for several check types in
            one read), so they are not read again. None reads them here.
        tapers: The check lane's ``load_taper_rules()`` when the caller already holds it.
            None reads it here.

    Never spends a condition: previews call this too (e.g. the standoff view). A once-only
    (UNTIL_USED) condition is spent by use, so a caller whose breakdown feeds a real roll
    calls ``world.conditions.services.spend_contributing_conditions(breakdown)`` after
    that roll (#4584). ``perform_check_with_modifiers`` already does.

    Returns:
        ModifierBreakdown whose .total is the sum of all contributions and
        whose .contributions list carries full source provenance.
    """
    # Lazy import avoids a circular dependency: world.conditions.services
    # already imports from world.checks, so a module-level import here would
    # create a cycle.  The noqa: PLC0415 token opts this import out of the
    # "no lazy imports" lint rule (same pattern used throughout the repo).
    from world.conditions.services import condition_contributions  # noqa: PLC0415

    contributions: list[ModifierContribution] = []

    # --- CONDITION contributions ---
    contributions.extend(condition_contributions(character_sheet, check_type, active_conditions))

    # --- ROLLMOD contribution ---
    # get_rollmod sums sheet_data.rollmod + account.player_data.rollmod;
    # it operates on the ObjectDB character, so walk back from the sheet.
    rollmod_value = get_rollmod(character_sheet.character)
    if rollmod_value != 0:
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.ROLLMOD,
                source_label="Roll modifier",
                value=rollmod_value,
            )
        )

    # Guard for SCENE, EQUIPMENT, CHARACTER, and EQUIPMENT-WALK blocks: only run DB
    # queries when check_type is a real persisted model instance.  Callers that mock
    # the check pipeline (e.g. combat resolver tests that pass MagicMock() as
    # offense_check_type) must not trigger live queries.  MagicMock has __iter__ and
    # satisfies hasattr(…, "as_sql"), causing Django to treat it as a SQL
    # subexpression and eventually call list(mock) → [] which raises "Field 'id'
    # expected a number but got []".  isinstance(check_type, Model) is False for
    # MagicMock — not a Django Model subclass — so this reliably skips queries for
    # mocks while remaining transparent for every real-code caller.
    from django.db.models import Model as _DjangoModel  # noqa: PLC0415

    # --- SCENE contributions ---
    # Lazy import: world.scenes.models imports from world.scenes.constants,
    # world.societies, etc. — no cycle risk, but we keep the lazy pattern
    # consistent with condition_contributions for uniformity and to avoid
    # loading the scenes app module at import time of checks.services.
    if scene is not None and isinstance(check_type, _DjangoModel):
        from world.scenes.models import SceneCheckModifier  # noqa: PLC0415

        scene_mods = list(
            SceneCheckModifier.objects.filter(
                scene=scene,
                check_type=check_type,
            ).select_related("scene")
        )
        contributions.extend(_scene_check_contributions(scene_mods, character_sheet.character))

    # --- EQUIPMENT contributions ---
    character = character_sheet.character
    if isinstance(check_type, _DjangoModel) and character is not None:
        item_mods = (
            list(item_modifiers)
            if item_modifiers is not None
            else equipped_item_check_modifiers(character_sheet, [check_type]).get(check_type.pk, [])
        )
        contributions.extend(_equipment_check_contributions(item_mods, character))

    # --- CHARACTER + EQUIPMENT-WALK + FASHION contributions (#767, #512) ---
    # All keyed off the same scoped ModifierTarget (the check's reverse
    # ``modifier_target`` OneToOne).  Reuses the isinstance guard above: mocked
    # check types must not hit the ORM, and a reverse OneToOne lookup on a
    # MagicMock would raise anyway.
    if isinstance(check_type, _DjangoModel):
        contributions.extend(
            _character_and_equipment_contributions(character_sheet, check_type, scene, skip_fashion)
        )

    # --- ASPECT contributions (#4827) ---
    # A distinction's +N on an Aspect reaches every check that weights that Aspect, scaled
    # by the check's aspect weight. Same isinstance guard: the reverse ``aspects`` manager
    # is real only on a model row.
    if isinstance(check_type, _DjangoModel):
        contributions.extend(_aspect_contributions(character_sheet, check_type))

    # --- CAPABILITY contributions (#2505) ---
    # Authored CheckTypeCapabilityModifier rows. Shares the _capability_point_allocation
    # helper with _calculate_capability_points (the roll path) so recorded provenance always
    # sums to exactly what moved total_points, never independently re-derived. Reuses the
    # isinstance guard: a mocked check_type has no real reverse ``capability_modifiers``
    # manager.
    if isinstance(check_type, _DjangoModel):
        contributions.extend(
            _capability_contributions(character_sheet, check_type, extra_traits=extra_traits)
        )

    # --- BOTCH IMMUNITY lines (#4386) ---
    # A value-0 "Cannot botch: <source>" line per source when the character holds niche
    # botch immunity here; the floor itself applies in ``_apply_outcome_guarantees``.
    if isinstance(check_type, _DjangoModel):
        contributions.extend(
            _botch_immunity_contributions(character_sheet, check_type, active_conditions)
        )

    # --- CALLER-SUPPLIED contributions (combat strain/affinity, effort, ...) ---
    # Appended last so the gathered condition/rollmod/scene ordering stays stable.
    if extra_contributions:
        contributions.extend(extra_contributions)

    # --- The light taper by kind (#4594) ---
    # Staff-tuned ModifierTaper rows name which source kinds taper in the check lane;
    # the breakdown's totals apply them. No rows = a plain sum, as before.
    return ModifierBreakdown(
        contributions=contributions,
        tapers=load_taper_rules(ModifierLane.CHECK) if tapers is None else tapers,
    )


def equipped_item_check_modifiers(
    character_sheet: "CharacterSheet",
    check_types: "Sequence[CheckType]",
) -> "dict[int, list[ItemCheckModifier]]":
    """The item check modifiers the sheet's worn items give on ``check_types``, by check type id.

    One read for every check type given. A check type with no modifier has no entry.

    requires_attunement (#3430): a flagged template only contributes when the SAME joined
    ItemInstance is both equipped by this character and attuned to them. Both legs of the
    attuned branch live in one Q() so Django's multi-valued-relationship join-sharing binds
    them to one instance row (the ratified apply-once stacking rule, see
    ItemTemplate.requires_attunement's help_text); an unflagged template only needs the
    equipped leg. The GROUP BY the annotation adds collapses multiple equipped or attuned
    instances of the same template to one contribution.

    #4628: the annotation runs over the same filtered instance join, so a row's
    ``item_level`` is the best quality-tier level among the instances that let it count
    (equipped, and attuned when required), never a carried spare's.
    """
    from world.items.models import ItemCheckModifier  # noqa: PLC0415

    rows = (
        ItemCheckModifier.objects.filter(
            Q(
                template__requires_attunement=False,
                template__instances__equipped_slots__character=character_sheet,
            )
            | Q(
                template__requires_attunement=True,
                template__instances__equipped_slots__character=character_sheet,
                template__instances__attuned_to_character_sheet=character_sheet,
            ),
            check_type__in=list(check_types),
        )
        .select_related("template")
        .annotate(item_level=Max("template__instances__quality_tier__modifier_level"))
    )
    by_check_type: dict[int, list[ItemCheckModifier]] = {}
    for row in rows:
        by_check_type.setdefault(row.check_type_id, []).append(row)
    return by_check_type


def _scene_check_contributions(
    scene_mods: "list[SceneCheckModifier]",
    character: "ObjectDB",
) -> list[ModifierContribution]:
    """SCENE contributions for a scene's authored surroundings (#4638).

    A row staff gave a level and a size reads the check lane's value table
    (``ValueTable.signed_value``) at that authored level, signed like its typed value,
    whoever rolls; any other row (or one no table row covers) is tenths of a rank at
    ``character``'s level (``bonus_points``). Both taper with the SCENE pile. The table
    loads only when a row is sized.
    """
    value_table = None
    if any(mod.modifier_size is not None and mod.modifier_level is not None for mod in scene_mods):
        value_table = load_value_table(ModifierLane.CHECK)
    contributions: list[ModifierContribution] = []
    for mod in scene_mods:
        sized = (
            value_table.signed_value(mod.modifier_value, mod.modifier_level, mod.modifier_size)
            if value_table is not None
            else None
        )
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.SCENE,
                source_label=f"Scene surroundings: {mod.scene.name}",
                value=bonus_points(mod.modifier_value, character) if sized is None else sized,
                level=mod.modifier_level if sized is not None else None,
                size=mod.modifier_size if sized is not None else None,
            )
        )
    return contributions


def _equipment_check_contributions(
    item_mods: "list[ItemCheckModifier]",
    character: "ObjectDB",
) -> list[ModifierContribution]:
    """EQUIPMENT contributions for a worn item's authored check modifiers (#4628).

    Each row carries the ``item_level`` its query annotated: the quality-tier level of
    the best worn instance of its template. A row with a size and a level reads the
    check lane's value table (``ValueTable.signed_value``), signed like its typed value;
    any other row (or one no table row covers) is tenths of a rank at the wearer's level
    (``bonus_points``). Both kinds taper with the EQUIPMENT pile. The table loads only when
    a row is sized.
    """
    value_table = None
    if any(mod.modifier_size is not None and mod.item_level is not None for mod in item_mods):
        value_table = load_value_table(ModifierLane.CHECK)
    contributions: list[ModifierContribution] = []
    for mod in item_mods:
        level = mod.item_level if mod.modifier_size is not None else None
        sized = (
            value_table.signed_value(mod.modifier_value, level, mod.modifier_size)
            if value_table is not None
            else None
        )
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.EQUIPMENT,
                source_label=f"Equipped: {mod.template.name}",
                value=bonus_points(mod.modifier_value, character) if sized is None else sized,
                # Level and size travel only with a table value, so provenance never
                # claims the table priced a row it had no cell for.
                level=level if sized is not None else None,
                size=mod.modifier_size if sized is not None else None,
            )
        )
    return contributions


def _check_points_of(
    detail: "ModifierSourceDetail",
    character: "ObjectDB",  # noqa: OBJECTDB_PARAM - the card's holder, as in bonus_points
) -> int:
    """What one card adds to a check. A typed bonus is a share of a rank (#6099).

    A sized base is priced already and a derived one is a number the character has, so
    those stay in points; what another card adds to them is still a typed bonus.
    """
    if detail.size is None and not detail.is_derived:
        return bonus_points(detail.final_value, character)
    return detail.base_value + bonus_points(detail.amplification, character)


def modifier_target_contributions(
    character_sheet: "CharacterSheet",
    target: "ModifierTarget",
    *,
    lane: str,
    inputs: "DerivedInputs | None" = None,
    equipment: bool = True,
) -> list[ModifierContribution]:
    """A ModifierTarget's CHARACTER and EQUIPMENT contributions, priced from ``lane``.

    ``equipment`` False gives the CHARACTER contributions alone (#5403).

    The one builder for these sources (#4726), shared by the check seam (the check
    type's scoped target, lane CHECK) and the stat read (``TraitHandler``, a stat's
    target, lane STAT):

    * CHARACTER: persistent CharacterModifier rows, one each (``get_modifier_breakdown``).
      A sized distinction effect is valued from ``lane``'s table at its holder's level
      and held-rank size (#4638, #4660); the other rows on this path (achievement
      rewards, form profiles, unsized distinctions) are tenths of a rank on lane CHECK
      (``bonus_points``) and points on the stat lane. Rows immunity blocks are left out.
    * EQUIPMENT, crafted: one per worn piece (#1567, #4628), so several pieces taper
      against each other. On an allure or majesty target, what a card's gear percent
      adds to their sum (#5381, ``gear_percent_bonus``) is one more, under its lever's
      own words, so a roll counts the same gear the sheet shows.
    * EQUIPMENT, walk: facet, covenant-role, covenant-level, mantle and motif passive
      bonuses (Spec D section 5.5) as one contribution. The vow terms (covenant role,
      covenant level, vow stat scaling) ride as the untapered ``vow_part`` (#4628).

    **No double count:** ``equipment_walk_parts`` is called directly, never
    ``get_modifier_total`` (which would re-add the rows emitted as CHARACTER).

    ``inputs`` (#4892) carries the derived-amount inputs only the caller knows: the technique
    damage step sets the soak of the opponent being hit. Omitted, a soak row reads 0.
    """
    # Mechanics' get_modifier_breakdown / ModifierBreakdown are distinct from
    # this module's checks ModifierBreakdown, so the import is aliased.
    from world.mechanics.constants import GEAR_PERCENT_CATEGORY_NAME  # noqa: PLC0415
    from world.mechanics.levers import lever_words  # noqa: PLC0415
    from world.mechanics.services import (  # noqa: PLC0415
        equipment_walk_parts,
        gear_percent_bonus,
        get_modifier_breakdown as get_character_modifier_breakdown,
    )

    character_breakdown = get_character_modifier_breakdown(
        character_sheet, target, value_lane=lane, inputs=inputs
    )
    contributions = [
        ModifierContribution(
            source_kind=ModifierSourceKind.CHARACTER,
            source_label=detail.source_name,
            value=detail.final_value
            if lane != ModifierLane.CHECK
            else _check_points_of(detail, character_sheet.character),
            level=detail.level,
            size=detail.size,
        )
        for detail in character_breakdown.sources
        if not detail.blocked_by_immunity and detail.final_value != 0
    ]
    if not equipment:
        return contributions

    character = character_sheet.character
    if character is not None:
        try:
            crafted_pieces = character.equipped_items.crafted_modifier_by_piece(target)
        except AttributeError:
            crafted_pieces = []
        if lane == ModifierLane.CHECK:
            crafted_pieces = [
                (piece, bonus_points(value, character)) for piece, value in crafted_pieces
            ]
        contributions.extend(
            ModifierContribution(
                source_kind=ModifierSourceKind.EQUIPMENT,
                source_label=f"Crafted: {piece.display_name}",
                value=value,
            )
            for piece, value in crafted_pieces
        )
        gear_bonus = gear_percent_bonus(
            character_sheet, target, sum(value for _piece, value in crafted_pieces)
        )
        if gear_bonus:
            contributions.append(
                ModifierContribution(
                    source_kind=ModifierSourceKind.EQUIPMENT,
                    source_label=lever_words(GEAR_PERCENT_CATEGORY_NAME, target.name.lower()),
                    value=gear_bonus,
                )
            )

    walk = equipment_walk_parts(character_sheet, target)
    if walk.total:
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.EQUIPMENT,
                source_label="Equipment & attunement",
                value=walk.total,
                vow_part=walk.vow_part,
            )
        )
    return contributions


def _character_and_equipment_contributions(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    scene: "Scene | None",
    skip_fashion: bool = False,
) -> list[ModifierContribution]:
    """Contributions keyed off the check's scoped ModifierTarget (#767, #512).

    Resolves ``check_type.modifier_target`` ONCE and shares it between the
    CHARACTER and EQUIPMENT sources (``modifier_target_contributions``, priced from
    the check lane) and FASHION: the perception-relative outfit bonus for the
    scene's societies (max across them), added only when a ``scene`` is supplied.
    Fashion is the check seam's alone; a stat read passes no perceiving society.

    The caller guards this with ``isinstance(check_type, Model)``; the reverse
    OneToOne lookup here would raise on a MagicMock.
    """
    from world.mechanics.services import fashion_outfit_bonus  # noqa: PLC0415

    try:
        scoped_target = check_type.modifier_target
    except ObjectDoesNotExist:
        scoped_target = None
    if scoped_target is None or not scoped_target.is_active:
        return []

    contributions = modifier_target_contributions(
        character_sheet, scoped_target, lane=ModifierLane.CHECK
    )

    # FASHION — perception-relative outfit bonus (best across scene societies).
    if scene is not None and not skip_fashion:
        from world.areas.services import societies_for_scene  # noqa: PLC0415

        societies = societies_for_scene(scene)
        fashion = max(
            (
                fashion_outfit_bonus(character_sheet, scoped_target, society)
                for society in societies
            ),
            default=0,
        )
        if fashion:
            contributions.append(
                ModifierContribution(
                    source_kind=ModifierSourceKind.FASHION,
                    source_label="Fashion",
                    value=fashion,
                )
            )

    return contributions


def _aspect_contributions(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
) -> list[ModifierContribution]:
    """Contributions on the targets of the Aspects this check weights (#4827).

    A distinction's ``+10 diplomacy`` lands on the Diplomacy Aspect's ``ModifierTarget``
    (``ModifierTarget.target_aspect``). Every check that lists Diplomacy in its
    ``CheckTypeAspect`` rows takes that bonus, multiplied by the row's weight and truncated
    toward zero, so a half-weight check gains half. The contributions keep their source
    kind (CHARACTER for a distinction row, EQUIPMENT for a worn piece or the walk), so the
    check lane's taper treats a card's Aspect bonus as the same pile as its other bonuses;
    only the label names the Aspect. The path term (``_calculate_aspect_bonus``, check
    weight x path weight x one level's width) is a different thing and is untouched: this
    needs no path, and an unsized one is tenths of a rank at the holder's level (ADR-6099).
    """
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    # No aspect target authored anywhere (the common case until the cards land): no
    # query at all, so every existing roll keeps its query budget.
    if not ModifierTarget.aspect_targets_exist():
        return []
    contributions: list[ModifierContribution] = []
    for check_aspect in check_type.cached_aspect_rows:
        target = ModifierTarget.get_for_aspect(check_aspect.aspect_id)
        if target is None or not target.is_active:
            continue
        weight = check_aspect.weight
        for contribution in modifier_target_contributions(
            character_sheet, target, lane=ModifierLane.CHECK
        ):
            value = int(contribution.value * weight)
            if value == 0:
                continue
            contributions.append(
                ModifierContribution(
                    source_kind=contribution.source_kind,
                    source_label=f"{contribution.source_label} ({check_aspect.aspect.name})",
                    value=value,
                    level=contribution.level,
                    size=contribution.size,
                    vow_part=int(contribution.vow_part * weight),
                )
            )
    return contributions


def _capability_contributions(
    character_sheet: "CharacterSheet",
    check_type: "CheckType",
    *,
    extra_traits: "Sequence[ExtraTraitTerm]" = (),
) -> list[ModifierContribution]:
    """CAPABILITY contributions from authored CheckTypeCapabilityModifier rows (#2505).

    Uses ``_capability_point_allocation`` — the same helper ``_calculate_capability_points``
    calls — so the per-row values recorded here (ModifierBreakdown / ConsequenceOutcomeModifier
    provenance) always sum EXACTLY to the same truncated total that moved ``total_points`` on
    the roll path. The truncated total is allocated back across rows by largest remainder
    (see ``_capability_point_allocation`` docstring); zero-value rows are dropped only AFTER
    that allocation. No authored rows -> nothing beyond the check type's cached capability
    rows is read (the curated gate).
    """
    capability_modifiers = list(check_type.cached_capability_rows)
    if not capability_modifiers:
        return []

    _total, allocated = _capability_point_allocation(
        character_sheet, check_type, capability_modifiers, extra_traits=extra_traits
    )

    contributions: list[ModifierContribution] = []
    for row, value in zip(capability_modifiers, allocated, strict=True):
        if value != 0:
            contributions.append(
                ModifierContribution(
                    source_kind=ModifierSourceKind.CAPABILITY,
                    source_label=f"Capability: {row.capability.name}",
                    value=value,
                )
            )
    return contributions
