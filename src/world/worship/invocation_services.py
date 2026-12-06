"""Invoking a being's favor before a check (#4333, design 1; ADR-4333-A).

A character with favor above zero calls on a being before a check. The system
rolls an invocation check first, and its outcome tier sets the bonus (a
``FavorOutcomeAward`` row of kind INVOCATION) added to the check that follows,
as a labelled ``ModifierContribution`` of kind FAVOR. Invoking never spends favor (a
divine intervention rescue does, ADR-4349); each
invocation writes a ``FavorInvocation`` row, which is both the weekly counter and
the log. Callers (mission options, scene checks, scene actions) own the check the
bonus lands on and where the lines are delivered.

Difficulty, in points: ``DevotionConfig.base_difficulty``, a word read at the level of the
scene the roll happens in (``invocation_level``, #5405), minus the Chosen ease (the
character's patron-target favor invocation total, from the Chosen distinction, read only
for a being she is the Chosen of; #4341), minus the favor ease at the configured
thresholds, minus the rest of her favor invocation total for the being
(``general_favor_modifier_total``). Never below
Trivial at that level. Eases add (ruling 12). The worn pieces carrying a facet the being
favors, the keepsakes of the being she carries and its Relic ease it too
(``worn_services.worn_meaning``, #4520, #4530), within
``DevotionConfig.invocation_meaning_ease_max``; a sacrifice does not read them, because the
item given up is its own ease.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.constants import ModifierSourceKind
from world.checks.gm_words import gm_word_difficulty
from world.checks.services import load_difficulty_tables
from world.checks.types import ModifierContribution
from world.mechanics.constants import FAVOR_INVOCATION_CATEGORY_NAME
from world.scenes.action_constants import DifficultyChoice
from world.scenes.level_services import level_for_character_scene, scene_level
from world.worship.constants import FavorAwardKind
from world.worship.exceptions import FavorInvocationRefused
from world.worship.favor_services import (
    chosen_patronage_of,
    general_favor_modifier_total,
    patron_modifier_total,
)
from world.worship.types import (
    InvocationBonusRow,
    InvocationChoice,
    InvocationDifficulty,
    InvocationEase,
    InvocationOption,
    InvocationOutcome,
    InvocationRequest,
    WornMeaning,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.display import CheckCard, ModifierLine
    from world.checks.models import CheckType
    from world.checks.services import DifficultyTables
    from world.game_clock.models import GameWeek
    from world.missions.models import MissionInstance
    from world.scenes.action_models import SceneActionRequest
    from world.scenes.models import Scene
    from world.traits.models import CheckOutcome
    from world.worship.models import DevotionConfig, FavorInvocation, WorshippedBeing

MSG_NO_FAVOR = "You have no favor with {being} to call on."
MSG_NO_USES = "You have called on {being} {uses} times this week already."
MSG_NOT_CONFIGURED = "Calling on favor is not set up yet; tell staff."
MSG_BEING_INACTIVE = "{being} cannot be called on."
MSG_NO_SUCH_BEING = "There is no such being to call on."
CHOSEN_EASE_LABEL = "You are {being}'s Chosen"
FAVOR_EASE_LABEL = "Your favor with {being}"
MODIFIER_EASE_LABEL = "Favor invocation modifiers for {being}"
WORN_EASE_LABEL = "What you wear: {pieces}"
CARRIED_EASE_LABEL = "What you wear or carry: {pieces}"


def get_devotion_config() -> DevotionConfig:
    """Lazy-create the ``DevotionConfig`` singleton (pk=1)."""
    from world.worship.models import DevotionConfig  # noqa: PLC0415

    config = DevotionConfig.objects.cached_singleton()
    if config is None:
        config, _ = DevotionConfig.objects.get_or_create(pk=1)
    return config


def band_for_points(points: int, level: int, tables: DifficultyTables | None = None) -> str:
    """The ``DifficultyChoice`` value nearest ``points`` at ``level``; a tie reads as the harder."""
    tables = load_difficulty_tables() if tables is None else tables
    by_band = {band: gm_word_difficulty(band, level, tables) for band in DifficultyChoice.values}
    return min(by_band, key=lambda band: (abs(by_band[band] - points), -by_band[band]))


def invocation_level(sheet: CharacterSheet, scene: Scene | None) -> int:
    """The level an invocation is measured at: ``scene``'s, else the character's own scene's."""
    if scene is not None:
        return scene_level(scene)
    return level_for_character_scene(sheet.character)


def invocation_check_type(being: WorshippedBeing) -> CheckType | None:
    """The being's own invocation check type, else the configured default (ruling 13)."""
    if being.invocation_check_type_id is not None:
        return being.invocation_check_type
    return get_devotion_config().invocation_check_type


def favor_with(sheet: CharacterSheet, being: WorshippedBeing) -> int:
    """The character's current favor with ``being`` (0 with no standing)."""
    from world.worship.models import DevotionStanding  # noqa: PLC0415

    standing = DevotionStanding.objects.filter(character_sheet=sheet, being=being).first()
    return standing.favor if standing is not None else 0


def favor_ease_for(
    sheet: CharacterSheet, being: WorshippedBeing, *, config: DevotionConfig | None = None
) -> InvocationEase | None:
    """The favor band's ease for ``sheet`` with ``being``, or None below the low band.

    The configured high band eases more than the low band. Read by the invocation check
    and by a pact's resist check (#4341), which eases by the same band.
    """
    config = config or get_devotion_config()
    favor = favor_with(sheet, being)
    if favor >= config.favor_ease_high_threshold:
        points = config.favor_ease_high_points
    elif favor >= config.favor_ease_low_threshold:
        points = config.favor_ease_low_points
    else:
        return None
    return InvocationEase(label=FAVOR_EASE_LABEL.format(being=being.name), points=points)


def invocation_difficulty(  # noqa: PLR0913 - the roll's context is co-equal keyword data
    sheet: CharacterSheet,
    being: WorshippedBeing,
    *,
    level: int,
    worn: WornMeaning | None = None,
    include_worn: bool = True,
    tables: DifficultyTables | None = None,
) -> InvocationDifficulty:
    """How hard ``sheet``'s invocation check against ``being`` is, with each ease.

    The base is the configured word at ``level``, and the eases never carry it below
    Trivial at ``level``. A loop passes one ``tables`` so the ladder loads once.

    The worn pieces that count with ``being`` ease it by their capped total
    (``worn_meaning``; pass ``worn`` when the caller already read it). A sacrifice passes
    ``include_worn=False``: the item given up is its own ease.
    """
    from world.worship.worn_services import worn_meaning  # noqa: PLC0415

    config = get_devotion_config()
    tables = load_difficulty_tables() if tables is None else tables
    base_points = gm_word_difficulty(config.base_difficulty, level, tables)
    eases: list[InvocationEase] = []
    if chosen_patronage_of(sheet, being) is not None:
        # No row when nothing eases it (no Chosen distinction designated or held).
        chosen_points = patron_modifier_total(sheet, being, FAVOR_INVOCATION_CATEGORY_NAME)
        if chosen_points:
            eases.append(
                InvocationEase(
                    label=CHOSEN_EASE_LABEL.format(being=being.name), points=chosen_points
                )
            )
    favor_ease = favor_ease_for(sheet, being, config=config)
    if favor_ease is not None:
        eases.append(favor_ease)
    eases.append(
        InvocationEase(
            label=MODIFIER_EASE_LABEL.format(being=being.name),
            points=general_favor_modifier_total(sheet, being, FAVOR_INVOCATION_CATEGORY_NAME),
        )
    )
    if include_worn:
        worn = worn if worn is not None else worn_meaning(sheet, being)
        if worn.ease:
            names = ", ".join(piece.item_name for piece in worn.counted)
            label = CARRIED_EASE_LABEL if worn.has_carried else WORN_EASE_LABEL
            eases.append(InvocationEase(label=label.format(pieces=names), points=worn.ease))
    floor = gm_word_difficulty(DifficultyChoice.TRIVIAL, level, tables)
    points = max(base_points - sum(ease.points for ease in eases), floor)
    return InvocationDifficulty(
        base_points=base_points,
        base_band=config.base_difficulty,
        eases=tuple(eases),
        points=points,
        band=band_for_points(points, level, tables),
    )


def eased_by_names(difficulty: InvocationDifficulty) -> tuple[str, ...]:
    """The name of each ease that applied to ``difficulty``, in the order they were read."""
    return tuple(ease.label for ease in difficulty.eases if ease.points > 0)


def eased_by_lines(
    sheet: CharacterSheet, difficulty: InvocationDifficulty
) -> tuple[ModifierLine, ...]:
    """Each ease that applied to ``difficulty`` as a modifier line: its label and size word.

    The size word comes from ``favor_bonus_word``, the function the bonus rows and the check
    card's modifier lines read sizes through. A bonus with no size shows an empty word.
    """
    from world.checks.constants import ModifierDirection  # noqa: PLC0415
    from world.checks.display import ModifierLine  # noqa: PLC0415

    return tuple(
        ModifierLine(
            label=ease.label,
            size=favor_bonus_word(sheet, ease.points),
            direction=ModifierDirection.BONUS,
        )
        for ease in difficulty.eases
        if ease.points > 0
    )


def invocation_check_card(
    sheet: CharacterSheet,
    being: WorshippedBeing,
    difficulty: InvocationDifficulty,
    scene: Scene | None = None,
) -> CheckCard | None:
    """The card for ``sheet``'s invocation check against ``being`` at ``difficulty``.

    Read from the inputs ``invoke_favor`` rolls with: the being's (or the default) check
    type, its tradition specialization, the invocation skill terms, and the modifiers
    ``perform_check_with_modifiers`` gathers, read at ``scene`` as ``invoke_favor`` reads
    them (scene surroundings and the fashion bonus a scene resolves). The invocation has no
    consequence pool. None when no check type is set up.
    """
    from world.checks.display import describe_check  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    check_type = invocation_check_type(being)
    if check_type is None:
        return None
    return describe_check(
        sheet.character,
        check_type,
        difficulty.points,
        specialization=being.tradition.rites_specialization,
        scene=scene,
        extra_traits=activity_skill_terms(MagicActivity.INVOCATION),
    )


def favor_bonus_word(sheet: CharacterSheet, bonus: int) -> str:
    """The size word ``bonus`` reads as for ``sheet``, the one a modifier line gives it.

    The same function the check card's modifier lines use (``modifier_size``) at the
    character's level. "" when the bonus is 0 or the value table gives no size a worth.
    """
    from world.checks.display import modifier_size  # noqa: PLC0415
    from world.checks.modifier_values import load_value_table  # noqa: PLC0415
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    size = modifier_size(bonus, None, get_character_path_level(sheet.character), load_value_table())
    return "" if size is None else size.label


def invocation_bonus_table(sheet: CharacterSheet) -> tuple[InvocationBonusRow, ...]:
    """Each result a roll can land on and its invocation bonus as a size word for ``sheet``,
    best first (no bonus where no row).

    Only the five canonical results are listed: other outcome rows (the ones a flee roll
    uses) are never what an invoked check lands on.
    """
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415
    from world.worship.models import FavorOutcomeAward  # noqa: PLC0415

    amounts = {
        award.outcome_tier_id: award.amount
        for award in FavorOutcomeAward.objects.filter(
            config=get_devotion_config(), kind=FavorAwardKind.INVOCATION
        )
    }
    outcomes = CheckOutcome.objects.filter(name__in=CANONICAL_OUTCOME_LEVELS).order_by(
        "-success_level", "name"
    )
    return tuple(
        InvocationBonusRow(
            outcome_name=outcome.name,
            success_level=outcome.success_level,
            has_bonus=bool(amounts.get(outcome.pk, 0)),
            size=favor_bonus_word(sheet, amounts.get(outcome.pk, 0)),
        )
        for outcome in outcomes
    )


def invocation_bonus_for(outcome: CheckOutcome | None) -> int:
    """The INVOCATION award for ``outcome``; no row (or no outcome) gives no bonus."""
    from world.worship.models import FavorOutcomeAward  # noqa: PLC0415

    if outcome is None:
        return 0
    award = FavorOutcomeAward.objects.filter(
        config=get_devotion_config(), kind=FavorAwardKind.INVOCATION, outcome_tier=outcome
    ).first()
    return award.amount if award is not None else 0


def outcome_award(kind: str, outcome: CheckOutcome | None) -> int | None:
    """The ``FavorOutcomeAward`` amount of ``kind`` for ``outcome``, or None when there is no
    outcome or no such row (#4349). A caller whose rule is "a missing row pays 0" reads
    ``outcome_award(...) or 0``."""
    from world.worship.models import FavorOutcomeAward  # noqa: PLC0415

    if outcome is None:
        return None
    row = FavorOutcomeAward.objects.filter(
        config=get_devotion_config(), kind=kind, outcome_tier=outcome
    ).first()
    return row.amount if row is not None else None


def partial_success_outcome() -> CheckOutcome | None:
    """The Partial Success tier, which an award read with no roll falls back to; found by its
    name, since other outcomes may share its level."""
    from world.traits.models import CheckOutcome  # noqa: PLC0415
    from world.worship.constants import PARTIAL_SUCCESS_NAME  # noqa: PLC0415

    return CheckOutcome.objects.filter(name=PARTIAL_SUCCESS_NAME).first()


def invocations_used(
    sheet: CharacterSheet, being: WorshippedBeing, *, game_week: GameWeek | None = None
) -> int:
    """How many invocations ``sheet`` has made of ``being`` this game week."""
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.worship.models import FavorInvocation  # noqa: PLC0415

    week = game_week if game_week is not None else get_current_game_week()
    return FavorInvocation.objects.filter(
        character_sheet=sheet, being=being, game_week=week
    ).count()


def invocation_refusal(
    sheet: CharacterSheet, being: WorshippedBeing, *, game_week: GameWeek | None = None
) -> str:
    """The player-facing reason ``sheet`` cannot invoke ``being`` now, or ""."""
    if not being.is_active:
        return MSG_BEING_INACTIVE.format(being=being.name)
    from world.worship.steward_services import stewarded_refusal  # noqa: PLC0415

    refusal = stewarded_refusal(sheet, being)
    if refusal:
        return refusal
    if favor_with(sheet, being) <= 0:
        return MSG_NO_FAVOR.format(being=being.name)
    per_week = get_devotion_config().invocations_per_week
    if invocations_used(sheet, being, game_week=game_week) >= per_week:
        return MSG_NO_USES.format(being=being.name, uses=per_week)
    if invocation_check_type(being) is None:
        return MSG_NOT_CONFIGURED
    return ""


def check_can_invoke(sheet: CharacterSheet, being: WorshippedBeing) -> None:
    """Raise ``FavorInvocationRefused`` with the reason when ``sheet`` cannot invoke."""
    refusal = invocation_refusal(sheet, being)
    if refusal:
        raise FavorInvocationRefused(refusal)


def find_being_to_invoke(sheet: CharacterSheet, name: str) -> WorshippedBeing | None:
    """The being a typed name means, for telnet: one the character holds a standing
    with first (exact name, then a name that starts with it), else any being with
    exactly that name, so the refusal can name it."""
    from world.worship.models import DevotionStanding, WorshippedBeing  # noqa: PLC0415

    name = name.strip()
    if not name:
        return None
    standings = DevotionStanding.objects.filter(character_sheet=sheet).select_related("being")
    exact = standings.filter(being__name__iexact=name).first()
    if exact is not None:
        return exact.being
    prefixed = standings.filter(being__name__istartswith=name).order_by("being__name").first()
    if prefixed is not None:
        return prefixed.being
    return WorshippedBeing.objects.filter(name__iexact=name).first()


def resolve_invocation_choice(sheet: CharacterSheet, choice: InvocationChoice) -> InvocationRequest:
    """Turn a request's or command's Call on favor choice into a checked request.

    Raises ``FavorInvocationRefused`` when the being does not exist or the
    character cannot invoke it now. The invocation rolls later, with its check.
    """
    from world.worship.models import WorshippedBeing  # noqa: PLC0415

    being = WorshippedBeing.objects.filter(pk=choice.being_id).first()
    if being is None:
        raise FavorInvocationRefused(MSG_NO_SUCH_BEING)
    check_can_invoke(sheet, being)
    return InvocationRequest(being=being, player_line=choice.player_line.strip())


def invocation_options(sheet: CharacterSheet, scene: Scene | None = None) -> list[InvocationOption]:
    """Every being ``sheet`` holds a standing with, for the Call on favor picker.

    A being the character cannot invoke now is listed with the reason, so the
    picker can show it greyed. Ordered by favor, highest first. ``scene`` is the scene the
    invocation will roll in, when the caller knows it; each card reads it.
    """
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.worship.models import DevotionStanding  # noqa: PLC0415
    from world.worship.worn_services import worn_meaning  # noqa: PLC0415

    week = get_current_game_week()
    per_week = get_devotion_config().invocations_per_week
    options: list[InvocationOption] = []
    level = invocation_level(sheet, scene)
    tables = load_difficulty_tables()
    standings = (
        DevotionStanding.objects.filter(character_sheet=sheet, being__is_active=True)
        .select_related("being")
        .order_by("-favor", "being__name")
    )
    for standing in standings:
        being = standing.being
        refusal = invocation_refusal(sheet, being, game_week=week)
        used = invocations_used(sheet, being, game_week=week)
        worn = worn_meaning(sheet, being) if standing.favor > 0 else None
        difficulty = (
            invocation_difficulty(sheet, being, level=level, worn=worn, tables=tables)
            if worn is not None
            else None
        )
        options.append(
            InvocationOption(
                being=being,
                favor=standing.favor,
                check_card=(
                    invocation_check_card(sheet, being, difficulty, scene)
                    if difficulty is not None
                    else None
                ),
                eased_by=eased_by_lines(sheet, difficulty) if difficulty is not None else (),
                uses_left=max(per_week - used, 0),
                uses_per_week=per_week,
                refusal=refusal,
                worn=worn,
            )
        )
    return options


def is_secret_faith(sheet: CharacterSheet, being: WorshippedBeing) -> bool:
    """True when ``being`` is the hidden second being on the character's declaration."""
    from world.worship.models import WorshipDeclaration  # noqa: PLC0415

    declaration = WorshipDeclaration.objects.filter(character_sheet=sheet).first()
    if declaration is None:
        return False
    return declaration.secret_being_id == being.pk and declaration.public_being_id != being.pk


def invocation_lines(
    *, actor_name: str, being: WorshippedBeing, player_line: str, outcome_name: str, secret: bool
) -> tuple[str, str, str]:
    """The (public call line, private call line, outcome line) strings (design 1).

    The mission log, the room and telnet use exactly these. A secret faith's
    public call line names no being and omits the player line; the acting player
    still sees their own line.
    """
    line = player_line.strip()
    private = (
        f"{actor_name} calls on {being.name}: {line}"
        if line
        else f"{actor_name} calls on {being.name}."
    )
    public = f"{actor_name} calls on something." if secret else private
    return public, private, f"{actor_name}'s invocation: {outcome_name}."


def invoke_favor(  # noqa: PLR0913 - the check's context is co-equal keyword data
    sheet: CharacterSheet,
    being: WorshippedBeing,
    *,
    actor_name: str,
    player_line: str = "",
    scene: Scene | None = None,
    mission_instance: MissionInstance | None = None,
    scene_action_request: SceneActionRequest | None = None,
) -> InvocationOutcome:
    """Roll ``sheet``'s invocation check against ``being`` and record it.

    Raises ``FavorInvocationRefused`` when favor is not above zero, the week's
    invocations are used, or no check type is configured. The check is
    ``perform_check_with_modifiers`` with the being's (or the default) invocation
    check type and the being's tradition specialization, at the difficulty from
    ``invocation_difficulty``; ordinary check modifiers apply. Favor is unchanged.
    ``actor_name`` is the presenting persona's name, which the lines carry.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.worship.models import FavorInvocation  # noqa: PLC0415
    from world.worship.worn_services import record_invocation_pieces, worn_meaning  # noqa: PLC0415

    check_can_invoke(sheet, being)
    check_type = invocation_check_type(being)
    worn = worn_meaning(sheet, being)
    level = invocation_level(sheet, scene)
    difficulty = invocation_difficulty(sheet, being, level=level, worn=worn)
    with transaction.atomic():
        result = perform_check_with_modifiers(
            sheet.character,
            check_type,
            target_difficulty=difficulty.points,
            specialization=being.tradition.rites_specialization,
            scene=scene,
            extra_traits=activity_skill_terms(MagicActivity.INVOCATION),
        )
        bonus = invocation_bonus_for(result.outcome)
        invocation = FavorInvocation.objects.create(
            character_sheet=sheet,
            being=being,
            game_week=get_current_game_week(),
            outcome_tier=result.outcome,
            bonus=bonus,
            worn_ease=worn.ease,
            player_line=player_line.strip(),
            scene=scene,
            mission_instance=mission_instance,
            scene_action_request=scene_action_request,
        )
        record_invocation_pieces(invocation, worn)
    contribution = invocation_contribution(invocation)
    public, private, outcome_line = invocation_lines(
        actor_name=actor_name,
        being=being,
        player_line=invocation.player_line,
        outcome_name=result.outcome_name,
        secret=is_secret_faith(sheet, being),
    )
    return InvocationOutcome(
        invocation=invocation,
        difficulty=difficulty,
        check_result=result,
        contribution=contribution,
        call_line=public,
        private_call_line=private,
        outcome_line=outcome_line,
    )


def invocation_contribution(invocation: FavorInvocation) -> ModifierContribution | None:
    """The labelled FAVOR line a recorded invocation adds to its check, or None
    when its tier gives no bonus."""
    if not invocation.bonus:
        return None
    being, outcome = invocation.being.name, invocation.outcome_tier.name
    return ModifierContribution(
        source_kind=ModifierSourceKind.FAVOR,
        source_label=f"{being}'s favor (invocation: {outcome})",
        value=invocation.bonus,
    )
