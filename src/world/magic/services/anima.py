"""Anima resource service functions for the magic system."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction

from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_values import level_baseline
from world.magic.models import CharacterAnima
from world.magic.types.ritual import AnimaRegenTickSummary, RitualOutcome

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models.affinity import Resonance
    from world.magic.models.anima import AnimaConfig
    from world.magic.models.ritual_check_config import RitualCheckConfig
    from world.magic.models.rituals import Ritual
    from world.roster.models import RosterEntry
    from world.scenes.models import Persona, Scene
    from world.skills.models import Skill
    from world.traits.models import CheckOutcome, Trait

logger = logging.getLogger(__name__)


def deduct_anima(character: ObjectDB, effective_cost: int, *, lethal: bool = True) -> int:
    """Deduct anima from character, returning the shortfall: the anima the cost took below 0.

    Uses select_for_update inside transaction.atomic for race-condition
    safety, following the ActionPointPool.spend() pattern.
    Returns 0 when she had the anima, else how many points she lacked.

    ``lethal`` defaults to ``True`` so existing callers are unaffected. In a
    NON-LETHAL encounter (``lethal=False``) the spend is clamped to the caster's
    available anima, so her pool never goes below 0 and no life force is drawn. The
    shortfall is still returned, since Soulfray counts it (#5397); a caller that turns it
    into Soulfray passes ``lethal=False`` on, which bounds the severity below the first
    death-risk stage.
    """
    if effective_cost <= 0:
        return 0

    with transaction.atomic():
        anima = CharacterAnima.objects.select_for_update().get(character_id=character.pk)
        shortfall = max(effective_cost - anima.current - anima.glut, 0)
        if not lethal:
            # Non-lethal: never spend past available anima — no life-force draw.
            effective_cost = min(effective_cost, anima.current + anima.glut)
        # #2853 ruled "spends draw glut first" (the feeding high burns before the
        # real pool); implemented here in #3001 — it was documented but inert.
        from_glut = min(effective_cost, anima.glut)
        remainder = effective_cost - from_glut
        anima.glut -= from_glut
        anima.current = max(anima.current - remainder, 0)
        anima.save(update_fields=["current", "glut"])
    return shortfall


def share_of_maximum(maximum: int, percent: int) -> int:
    """``percent`` of a maximum anima, rounded up (#5664)."""
    return -(-maximum * percent // 100)


def anima_is_lost(character_sheet: CharacterSheet) -> bool:
    """True while the character is in their old-age dying window: they have no anima (#5664)."""
    vitals = character_sheet.vitals_or_none
    return vitals is not None and vitals.aging_death_ic_deadline is not None


def _level_maximum(level: int, config: AnimaConfig) -> int:
    """Maximum anima at ``level``: the ANIMA_POOL row, or the quiescent pool below level 1."""
    if level < 1:
        return config.level_zero_maximum
    return level_baseline(level, ModifierLane.ANIMA_POOL)


def _store_maximum(anima: CharacterAnima, level_maximum: int, *, dying: bool) -> bool:
    """Put a recalculated maximum on the row, in memory. True when a column changed.

    While Audere holds, ``level_maximum`` is stored in ``pre_audere_maximum``, which Audere
    restores when it ends, and the Audere bonus stays on top of it. A dying character has a
    maximum, ``current`` and ``glut`` of 0. ``current`` is lowered to the maximum, never raised.
    """
    before = (anima.maximum, anima.current, anima.glut, anima.pre_audere_maximum)
    if dying:
        level_maximum = 0
        anima.glut = 0
    maximum = level_maximum
    if anima.pre_audere_maximum is not None:
        if not dying:
            maximum += anima.maximum - anima.pre_audere_maximum
        anima.pre_audere_maximum = level_maximum
    anima.maximum = maximum
    anima.current = min(anima.current, maximum)
    return before != (anima.maximum, anima.current, anima.glut, anima.pre_audere_maximum)


#: The columns ``_store_maximum`` may change.
_MAXIMUM_COLUMNS = ("maximum", "current", "glut", "pre_audere_maximum")


def _recalculate_row(
    anima: CharacterAnima,
    *,
    level: int | None,
    dying: bool,
    config: AnimaConfig,
    missing_levels: set[int],
) -> bool:
    """The daily tick's recalculation of one row, in memory. True when a column changed.

    A character with no class level (``level`` is None) keeps the maximum on the row unless
    dying, so an NPC made with a tiny pool keeps it (#5664). ``missing_levels`` collects the
    levels already logged as having no row, so one tick logs each of them once.
    """
    if dying:
        return _store_maximum(anima, 0, dying=True)
    if level is None:
        return False
    try:
        level_maximum = _level_maximum(level, config)
    except ModifierConfigError:
        # One level with no row must not stop everyone else's recovery.
        if level not in missing_levels:
            missing_levels.add(level)
            logger.exception("Maximum anima not recalculated at level %s.", level)
        return False
    return _store_maximum(anima, level_maximum, dying=False)


def recompute_max_anima(character_sheet: CharacterSheet) -> int:
    """Recompute maximum anima from character level (#3001).

    maximum = ``AnimaConfig.level_zero_maximum`` at level < 1, else the ANIMA_POOL lane's
    ``ModifierLevelBaseline`` at that level (#5093), and 0 in an old-age dying window
    (#5664). Raising the maximum never fills it — ``current`` is untouched on growth (a
    fresh level is a big empty pool begging for ritual, feeding, or blood) and clamped on
    shrink (clamp-not-injure, mirroring ``recompute_max_health``). ``_store_maximum``
    says what happens while Audere holds.

    Returns the stored maximum, or 0 when the sheet has no CharacterAnima row.
    """
    from world.magic.models.anima import AnimaConfig  # noqa: PLC0415
    from world.progression.services.advancement import primary_class_level  # noqa: PLC0415

    try:
        anima = character_sheet.anima
    except CharacterAnima.DoesNotExist:
        return 0

    dying = anima_is_lost(character_sheet)
    # No CharacterClassLevel row at all = a true level-0 quiescent (NPCs, sheets
    # mid-CG) — get_character_path_level's default of 1 would wrongly give them
    # a Gifted-sized pool, so detect rowlessness explicitly.
    class_level = primary_class_level(character_sheet.character)
    level = class_level.level if class_level is not None else 0
    level_maximum = 0 if dying else _level_maximum(level, AnimaConfig.get_singleton())
    if _store_maximum(anima, level_maximum, dying=dying):
        anima.save(update_fields=list(_MAXIMUM_COLUMNS))
    return anima.maximum


def character_scene_action_rituals(character_id: int) -> QuerySet[Ritual]:
    """The SCENE_ACTION rituals the character knows: her anima ritual (#5280).

    The anima ritual is in character, so it belongs to the character, never to the account
    that plays her: it is the ritual her roster entry has a ``CharacterRitualKnowledge`` row
    for, which creation writes beside the ritual. Takes the character's id (a CharacterSheet
    shares its character's pk), so it works for a character nobody is logged in as.
    """
    from world.magic.constants import RitualExecutionKind  # noqa: PLC0415
    from world.magic.models.rituals import Ritual  # noqa: PLC0415

    return Ritual.objects.filter(
        known_by_records__roster_entry__character_sheet_id=character_id,
        execution_kind=RitualExecutionKind.SCENE_ACTION,
    )


def get_character_anima_ritual(character):  # noqa: OBJECTDB_PARAM — Evennia character
    """The character's own SCENE_ACTION ritual (with check_config), or None."""
    return (
        character_scene_action_rituals(character.pk)
        .select_related("check_config")
        .order_by("pk")
        .first()
    )


def ritual_succeeded(outcome: CheckOutcome) -> bool:
    """True when a roll counts as a success for the anima ritual: Partial Success and above.

    The one place the boundary lives (maintainer ruling, 2026-11-22). A success pays its own
    tier's anima budget and resonance award; only Failure and Critical Failure are failures,
    and a failed roll gives no anima and no Primal resonance.
    """
    return outcome.success_level >= 0


def _chosen_patron_share(character_sheet: CharacterSheet, outcome: object) -> tuple[str, int]:
    """(the patron's name, the percent of maximum anima it adds) when the character is a Chosen
    whose patron favor meets the Chosen favor config's threshold: the CHOSEN_ANIMA award for the
    ritual's result (#2550, #4349, #5664). ("", 0) otherwise."""
    from world.worship.constants import FavorAwardKind  # noqa: PLC0415
    from world.worship.favor_services import chosen_patronages_for  # noqa: PLC0415
    from world.worship.invocation_services import outcome_award  # noqa: PLC0415
    from world.worship.services import get_chosen_favor_config  # noqa: PLC0415

    patronages = chosen_patronages_for(character_sheet)
    if not patronages or patronages[0].favor < get_chosen_favor_config().anima_recovery_threshold:
        return "", 0
    share = outcome_award(FavorAwardKind.CHOSEN_ANIMA, outcome) or 0  # ty: ignore[invalid-argument-type]
    return patronages[0].being.name, share


def apply_anima_ritual_outcome(  # noqa: PLR0913
    *,
    ritual: Ritual,
    outcome: CheckOutcome,
    scene: Scene,
    character_sheet: CharacterSheet,
    partner_sheet: CharacterSheet | None = None,
    performer_persona: Persona | None = None,
) -> RitualOutcome:
    """Apply a pre-computed check outcome to anima/soulfray + create audit row.

    ``resolve_ritual_request`` (the partner ritual's accepted request) drives the check and
    passes the outcome here.

    Args:
        ritual: The Ritual (SCENE_ACTION kind) being performed.
        outcome: The check outcome / result object (must have success_level).
        scene: The scene in which the ritual is performed.
        character_sheet: The character performing the ritual.
        partner_sheet: The character who took part (#5181), recorded on the performance row.
        performer_persona: The persona the performer wore (the request's initiator persona),
            recorded on the performance row so the partner's card never shows a masked name.

    Returns:
        RitualOutcome describing what was recovered and reduced.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.conditions.services import decay_condition_severity  # noqa: PLC0415
    from world.magic.exceptions import RitualAlreadyPerformedThisScene  # noqa: PLC0415
    from world.magic.models.anima import AnimaRitualPerformance  # noqa: PLC0415
    from world.magic.models.soulfray import SoulfrayConfig  # noqa: PLC0415
    from world.magic.services.soulfray import soulfray_condition_id  # noqa: PLC0415

    character = character_sheet.character

    config = SoulfrayConfig.objects.cached_singleton()
    succeeded = ritual_succeeded(outcome)
    # A failed roll gives no anima and eases no Soulfray, whatever the tier's row holds.
    budget_percent = _budget_percent_for_outcome(outcome) if succeeded else 0

    anima = CharacterAnima.objects.select_for_update().get(character=character_sheet)
    budget = share_of_maximum(anima.maximum, budget_percent)

    # Once per scene must hold when two requests resolve at once: the lock above makes the second
    # wait for the first to commit, and only then does this read, so it sees the first's row.
    if has_performed_anima_ritual_in_scene(ritual=ritual, scene=scene):
        raise RitualAlreadyPerformedThisScene

    soulfray_inst = (
        ConditionInstance.objects.select_for_update()
        .filter(target=character, condition_id=soulfray_condition_id(), resolved_at__isnull=True)
        .first()
    )

    severity_reduced = 0
    soulfray_resolved = False
    stage_after = None
    if soulfray_inst is not None:
        stage_after = soulfray_inst.current_stage
    # checks.CheckType is content-repo-owned (#2698); SoulfrayConfig.
    # resilience_check_type is a required FK, so seed_magic_config() skips the
    # singleton entirely when the "Magical Endurance" CheckType isn't
    # authored — config may legitimately be None here. Severity reduction is
    # skipped gracefully (the anima refill below still applies, and
    # soulfray_stage_after still reports the current stage above) rather than
    # crashing on config.ritual_severity_cost_per_point.
    if soulfray_inst is not None and config is not None:
        while budget >= config.ritual_severity_cost_per_point and soulfray_inst.severity > 0:
            decay_result = decay_condition_severity(soulfray_inst, amount=1)
            severity_reduced += 1
            budget -= config.ritual_severity_cost_per_point
            stage_after = decay_result.new_stage
            if decay_result.resolved:
                soulfray_resolved = True
                break

    # Chosen patronage share (#2550, #4349): the CHOSEN_ANIMA award for the ritual's result,
    # a share of the maximum, additive to the leftover budget after soulfray reduction,
    # before the anima refill. Both call paths (resolve_ritual_request and
    # _resolve_anima_ritual) converge here.
    patron_name, patron_percent = ("", 0)
    if succeeded:
        patron_name, patron_percent = _chosen_patron_share(character_sheet, outcome)
    patron_share = share_of_maximum(anima.maximum, patron_percent)
    budget += patron_share

    anima_before = anima.current
    anima.current = min(anima.current + max(0, budget), anima.maximum)

    success_level = outcome.success_level
    if success_level >= 2:  # noqa: PLR2004 - chart success degrees
        anima.current = anima.maximum

    anima.save(update_fields=["current"])
    anima_recovered = anima.current - anima_before
    # A critical success refills anima whatever the patron adds, and the patron's share cannot
    # be more than what was recovered: the line the player reads names only what it did.
    patron_bonus = 0 if success_level >= 2 else min(patron_share, anima_recovered)  # noqa: PLR2004

    performance = AnimaRitualPerformance.objects.create(
        ritual=ritual,
        scene=scene,
        was_successful=succeeded,
        anima_recovered=anima_recovered,
        outcome=outcome,
        severity_reduced=severity_reduced,
        target_character=partner_sheet,
        performer_persona=performer_persona,
    )

    return RitualOutcome(
        performance=performance,
        outcome=outcome,
        severity_reduced=severity_reduced,
        anima_recovered=anima_recovered,
        soulfray_stage_after=stage_after,
        soulfray_resolved=soulfray_resolved,
        patron_bonus=patron_bonus,
        patron_name=patron_name if patron_bonus else "",
    )


def _uniquify_ritual_name(base: str) -> str:
    """Return ``base``, or ``base (2)``/``base (3)``/… when the name is taken.

    ``Ritual.name`` is ``unique=True``, and a player's anima ritual name defaults to
    ``"<first name>'s Anima Ritual"`` — so two characters sharing a first name used to
    collide, and because provisioning runs inside character creation's atomic block the
    ``IntegrityError`` rolled back the entire finalization (#2724). Collisions are
    routine rather than exotic, so they are resolved silently instead of surfaced: the
    player never learns that another character took the name.

    Terminates because each candidate is distinct and only finitely many rows exist.
    Truncates the base so a suffixed result still fits ``max_length``.

    NOT race-safe by itself: this does a plain ``SELECT`` and returns — the actual
    ``INSERT`` happens later, in a separate statement, so two concurrent callers can
    both pass this check for the same candidate before either commits (TOCTOU under
    PostgreSQL READ COMMITTED). The retry loop in `provision_player_anima_ritual`'s
    caller is what closes that window; this function only narrows it.
    """
    from world.magic.models.rituals import Ritual  # noqa: PLC0415

    # Django's public-if-underscored model-introspection API.
    max_length = Ritual._meta.get_field("name").max_length  # noqa: SLF001
    candidate = base[:max_length]
    if not Ritual.objects.filter(name=candidate).exists():
        return candidate
    attempt = 2
    while True:
        suffix = f" ({attempt})"
        candidate = f"{base[: max_length - len(suffix)]}{suffix}"
        if not Ritual.objects.filter(name=candidate).exists():
            return candidate
        attempt += 1


# Cap on create-Ritual retries after a name-uniqueness race (#2724 follow-up). Each
# attempt re-samples _uniquify_ritual_name inside its own savepoint (nested
# transaction.atomic()); on IntegrityError the savepoint rolls back cleanly so the
# surrounding finalize_magic_data atomic block stays usable, and the next attempt
# tries again against the now-updated row set. Exhausting every attempt means
# max_length-truncated candidates are colliding faster than we can resolve them — no
# longer "routine" — so the final IntegrityError is deliberately left to propagate
# (see the raise below) rather than silently skipping ritual creation for the player.
_RITUAL_NAME_ATTEMPTS = 5


#: The placeholder description a new character's anima ritual starts with (#5206: the
#: waiting sheet shows the same words before the ritual exists).
ANIMA_RITUAL_DESCRIPTION = (
    "A personal ritual for restoring anima. "
    "Edit this description to match your character's practice."
)


@transaction.atomic
def provision_player_anima_ritual(  # noqa: PLR0913
    account: AccountDB,
    character_sheet: CharacterSheet,
    roster_entry: RosterEntry,
    *,
    ritual_name: str,
    stat: Trait | None = None,
    skill: Skill | None = None,
    primal_resonance: Resonance | None = None,
    outward_resonance: Resonance | None = None,
    description: str = ANIMA_RITUAL_DESCRIPTION,
) -> Ritual | None:
    """Create a SCENE_ACTION Ritual + sidecar + CharacterRitualKnowledge for a player.

    The stat and skill set here are the ritual's own roll. No magic check reads them: it
    rolls the Path's stats and the technique's skill (#5394).

    Written for character creation finalization (Phase 8 §8.1; explicit
    stat/skill wiring #2426). When ``stat``/``skill`` are provided, they are
    used as-is — no default resolution. When omitted, falls back to
    Willpower for the stat and the character's highest-valued skill (or the
    first active skill) for the skill. Both can be changed post-CG via the
    ritual management UI. Narrative prose is derived from ``ritual_name``; the
    description is the player's own when given, else a placeholder.

    Returns the created Ritual, or None when no suitable stat/skill can be
    resolved (logged as a warning — finalization is not blocked).

    Args:
        account: The player account (author_account on the Ritual).
        character_sheet: The character's CharacterSheet.
        roster_entry: The character's RosterEntry (for CharacterRitualKnowledge).
        ritual_name: Name for the Ritual row (also seeds description/narrative prose).
        stat: Explicit Anima Check stat; falls back to Willpower when None.
        skill: Explicit Anima Check skill; falls back to the character's
            highest-valued skill (or first active skill) when None.
        primal_resonance: The Primal resonance the ritual grows for its performer
            (the CG pick, #5280), written onto the created ``RitualCheckConfig``.
            ``None`` when unset (legacy/test-only callers).
        outward_resonance: The Celestial or Abyssal resonance the ritual reaches for
            in its partner, written onto the same row. ``None`` when unset.
        description: What the player wrote the ritual is (#5210); the placeholder when
            omitted.
    """
    from world.magic.constants import RitualExecutionKind  # noqa: PLC0415
    from world.magic.models import CharacterRitualKnowledge  # noqa: PLC0415
    from world.magic.models.ritual_check_config import RitualCheckConfig  # noqa: PLC0415
    from world.magic.models.rituals import Ritual  # noqa: PLC0415
    from world.skills.models import Skill  # noqa: PLC0415
    from world.traits.models import Trait, TraitType  # noqa: PLC0415

    character = character_sheet.character

    # 1. Resolve stat — explicit CG pick wins; else default to Willpower.
    stat_trait = stat
    if stat_trait is None:
        try:
            stat_trait = Trait.objects.get(name="willpower", trait_type=TraitType.STAT)
        except Trait.DoesNotExist:
            logger.warning(
                "provision_player_anima_ritual: Willpower stat not found; skipping ritual "
                "creation for character %s",
                character.pk,
            )
            return None

    # 2. Resolve skill — explicit CG pick wins; else the character's highest CG
    #    skill value.
    if skill is None:
        rated = sorted(
            character.traits.get_traits_by_type(TraitType.SKILL).values(),
            key=lambda row: row.value,
            reverse=True,
        )
        skill = next((row.trait for row in rated), None)
        if skill is None:
            # Fallback: first active skill in the database (edge case for test accounts).
            skill = Skill.objects.filter(is_active=True).first()

    if skill is None:
        logger.warning(
            "provision_player_anima_ritual: No skill available; skipping ritual "
            "creation for character %s",
            character.pk,
        )
        return None

    # 3. Create the Ritual row (no service_function_path, no flow — SCENE_ACTION).
    # Description and narrative prose are placeholder text editable post-CG.
    # _uniquify_ritual_name's uniqueness check and this create() are two separate
    # statements, so a concurrent request can pass the check for the same candidate
    # before either commits (#2724 follow-up). Each attempt runs in its own nested
    # transaction.atomic() (a savepoint): a losing IntegrityError rolls back just that
    # savepoint, leaving the outer finalize_magic_data atomic block usable for the next
    # attempt — a bare try/except here would instead poison the whole outer transaction
    # (any further query would raise TransactionManagementError).
    ritual: Ritual | None = None
    for attempt in range(_RITUAL_NAME_ATTEMPTS):
        try:
            with transaction.atomic():
                ritual = Ritual.objects.create(
                    name=_uniquify_ritual_name(ritual_name),
                    description=description,
                    narrative_prose=f"{ritual_name} is performed to restore anima.",
                    execution_kind=RitualExecutionKind.SCENE_ACTION,
                    service_function_path="",
                    author_account=account,
                )
            break
        except IntegrityError:
            if attempt == _RITUAL_NAME_ATTEMPTS - 1:
                # Every retry raced and lost the same name-uniqueness race — deliberately
                # not swallowed: raising is safer than silently skipping ritual creation.
                raise
            continue
    # Unreachable with ritual still None: every loop exit is either `break` (ritual
    # just assigned) or `raise` (propagates, skipping everything below).
    assert ritual is not None  # noqa: S101  # type narrowing for mypy/ty

    # 4. Synthesize the character's own check type (#1306), rolled by this ritual only:
    # a magic check rolls the Path's stats and the technique's skill (#5394). Idempotent.
    from world.magic.seeds_checks import (  # noqa: PLC0415
        ensure_character_magic_check_type,
    )

    check_type = ensure_character_magic_check_type(character_sheet, stat=stat_trait, skill=skill)

    RitualCheckConfig.objects.create(
        ritual=ritual,
        stat=stat_trait,
        skill=skill,
        check_type=check_type,
        primal_resonance=primal_resonance,
        outward_resonance=outward_resonance,
    )

    # 5. Grant knowledge so the ritual appears in the scene action menu.
    CharacterRitualKnowledge.objects.get_or_create(
        roster_entry=roster_entry,
        ritual=ritual,
        defaults={"learned_from": None},
    )

    return ritual


ALREADY_HAS_ANIMA_RITUAL = (
    "This character already has an anima ritual. Edit it from the Rituals page."
)
#: Staff only: a ritual is known through a roster entry, and an NPC sheet has none.
NOT_ON_THE_ROSTER = "Only a character on the roster can know an anima ritual."


@transaction.atomic
def define_anima_ritual(  # noqa: PLR0913 - the player's six picks plus who and for whom
    sheet: CharacterSheet,
    account: AccountDB,
    *,
    name: str,
    description: str,
    stat: Trait,
    skill: Skill,
    primal: Resonance | None = None,
    outward: Resonance | None = None,
) -> Ritual:
    """Create a character's first anima ritual from the player's own picks, for free (#5210).

    The one writer of a first ritual from a player's choices. The form reaches it through
    ``create_first_ritual`` (``world.npc_services.anima_ritual_teaching``), which decides
    whether an NPC teaches it (#5603). A mission step waiting for her to learn a ritual
    moves on here, whichever way she learned it. It locks the
    sheet row so two creates racing cannot both pass, refuses a character who already has
    an anima ritual, checks the stat and skill (``validate_anima_check_picks``) and, when
    any resonance is picked, the picks (``check_anima_ritual_picks``). Picks are optional:
    an empty pair can be set later through the free setup.

    Raises:
        AnimaRitualDefineError: she already has an anima ritual.
        AnimaCheckChangeError: a stat that is not a statistic, or a Magic skill.
        AnimaRitualPickError: an unheld or wrong-affinity resonance.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.magic.exceptions import AnimaRitualDefineError  # noqa: PLC0415
    from world.magic.services.anima_ritual_picks import (  # noqa: PLC0415
        check_anima_ritual_picks,
    )
    from world.missions.constants import ExternalAct  # noqa: PLC0415
    from world.missions.services.external_acts import notify_external_act  # noqa: PLC0415

    # Lock the sheet row: the "already has one" check and the create must not interleave.
    list(CharacterSheet.objects.select_for_update().filter(pk=sheet.pk).values_list("pk"))
    entry = sheet.roster_entry_or_none
    if entry is None:
        raise AnimaRitualDefineError(NOT_ON_THE_ROSTER)
    if get_character_anima_ritual(sheet.character) is not None:
        raise AnimaRitualDefineError(ALREADY_HAS_ANIMA_RITUAL)
    validate_anima_check_picks(stat, skill)
    if primal is not None or outward is not None:
        check_anima_ritual_picks(sheet, primal, outward)
    ritual = provision_player_anima_ritual(
        account,
        sheet,
        entry,
        ritual_name=name,
        stat=stat,
        skill=skill,
        primal_resonance=primal,
        outward_resonance=outward,
        description=description,
    )
    # Both stat and skill are given, so provisioning never takes its no-skill exit.
    assert ritual is not None  # noqa: S101  # type narrowing
    notify_external_act(sheet, ExternalAct.ANIMA_RITUAL_LEARNED)
    return ritual


MAGIC_SKILL_REFUSAL = (
    "Choose a skill outside the Magic category. Your magic already adds its own skill to "
    "every roll."
)
NOT_A_STAT_REFUSAL = "Choose one of the statistics."


def validate_anima_check_picks(stat: Trait | None, skill: Skill | None) -> None:
    """Refuse a stat that is not a STAT trait and a Magic-category skill (#5222).

    These are the picks of the ritual's own roll; no magic check reads them (#5394). A
    Magic skill is refused because the ritual's roll adds the Magic skills staff mapped to
    it as terms of its own (``MagicActivity.ANIMA_RITUAL``), so picking one here could
    count it twice.
    """
    from world.magic.exceptions import AnimaCheckChangeError  # noqa: PLC0415
    from world.magic.services.magic_skills import magic_category_skills  # noqa: PLC0415
    from world.traits.models import TraitType  # noqa: PLC0415

    if stat is not None and stat.trait_type != TraitType.STAT:
        raise AnimaCheckChangeError(NOT_A_STAT_REFUSAL, field="stat_id")
    if skill is not None and magic_category_skills().filter(pk=skill.pk).exists():
        raise AnimaCheckChangeError(MAGIC_SKILL_REFUSAL, field="skill_id")


@transaction.atomic
def change_anima_check(
    config: RitualCheckConfig, *, stat: Trait | None = None, skill: Skill | None = None
) -> RitualCheckConfig:
    """Set a new statistic and/or skill on an anima ritual and make the roll follow (#5222).

    The ritual rolls the character's own ``CheckType``, not the config's ``stat`` and
    ``skill`` columns, so writing the columns alone changes only what the sheet shows. No
    magic check reads either: it rolls the Path's stats and the technique's skill (#5394).
    When the config points at a per-character check type (``owner_sheet`` set), this
    rebuilds it through ``ensure_character_magic_check_type`` (the one builder) and then
    removes the old STAT and SKILL trait rows, so it keeps exactly one of each. The Arcana
    aspect and every row of any other check type are untouched. A config on a shared,
    authored check type (a staff-made ritual) has only its columns updated.

    Raises ``AnimaCheckChangeError`` for a stat that is not a STAT trait or a Magic skill.
    """
    from world.checks.models import CheckTypeTrait  # noqa: PLC0415
    from world.magic.seeds_checks import ensure_character_magic_check_type  # noqa: PLC0415
    from world.traits.models import TraitType  # noqa: PLC0415

    validate_anima_check_picks(stat, skill)
    if stat is not None:
        config.stat = stat
    if skill is not None:
        config.skill = skill
    config.save(update_fields=[name for name, value in (("stat", stat), ("skill", skill)) if value])

    check_type = config.check_type
    if check_type is None or check_type.owner_sheet_id is None:
        return config
    check_type = ensure_character_magic_check_type(
        check_type.owner_sheet, stat=config.stat, skill=config.skill
    )
    CheckTypeTrait.objects.filter(
        check_type=check_type, trait__trait_type__in=[TraitType.STAT, TraitType.SKILL]
    ).exclude(trait__in=[config.stat, config.skill]).delete()
    if config.check_type_id != check_type.pk:
        config.check_type = check_type
        config.save(update_fields=["check_type"])
    return config


def has_performed_anima_ritual_in_scene(
    *,
    ritual: Ritual,
    scene: Scene,
) -> bool:
    """Return True when the given ritual has already been performed in this scene.

    Used by the menu contributor to enforce the once-per-scene cap without
    re-running the full gate logic in ``check_partner_ritual``.
    """
    from world.magic.models.anima import AnimaRitualPerformance  # noqa: PLC0415

    return AnimaRitualPerformance.objects.filter(ritual=ritual, scene=scene).exists()


def anima_ritual_open_in_scene(
    character,  # noqa: OBJECTDB_PARAM — Evennia character
    scene: Scene,
) -> bool:
    """True when the character has an Anima ritual set up and not yet performed in ``scene``.

    One query, so the persona menu can tell the web client whether to offer the ritual (#5181).
    The ritual and the once-per-scene cap are the same ones ``check_partner_ritual`` enforces.
    """
    return (
        character_scene_action_rituals(character.pk)
        .filter(check_config__check_type__isnull=False)
        .exclude(performances__scene=scene)
        .exists()
    )


def _budget_percent_for_outcome(outcome: object) -> int:
    """Return the ritual's budget, in percent of maximum anima, for a successful roll's tier.

    The budget eases Soulfray first and restores anima with the rest (#5664).
    ``apply_anima_ritual_outcome`` calls this only when ``ritual_succeeded`` is true (Partial
    Success and above), so a Failure or Critical Failure roll never reads its tier's row: those
    two rows hold no meaning (#5280). The success tiers must be seeded (unlike
    GangTurfReputationAward's "missing row = 0" convention): a missing anima budget must not
    silently grant 0 recovery on a legitimate ritual attempt.

    Raises AnimaRitualBudgetAward.DoesNotExist if a success tier has no authored row.
    """
    from world.magic.models.soulfray import AnimaRitualBudgetAward  # noqa: PLC0415

    return AnimaRitualBudgetAward.objects.get(outcome_tier=outcome).budget


def _recover_share(anima: CharacterAnima, percent: int) -> bool:
    """Add ``percent`` of the maximum to ``current``, in memory. True when any was regained."""
    # Anima rituals, feeding, and blood sacrifice are the main way back; this is the floor
    # under them.
    regained = share_of_maximum(anima.maximum, percent)
    if regained <= 0:
        return False
    anima.current = min(anima.current + regained, anima.maximum)
    return True


def anima_regen_tick() -> AnimaRegenTickSummary:
    """Scheduler entry point. Daily anima regen across all characters.

    Per spec §5.5. First recalculates every character's maximum (``_recalculate_row``), so a
    staff edit of a level's row reaches everyone within a day (#5664). Then recovers
    ``daily_regen_percent`` of the maximum, rounded up, skipping engaged characters,
    characters whose active condition stages carry the blocking Property, and appetite
    holders. Levels, dying characters and skip sets are bulk-fetched before the loop to
    avoid N+1.
    """
    from world.classes.models import CharacterClassLevel  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.models.anima import AnimaConfig  # noqa: PLC0415
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415
    from world.mechanics.models import Property  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    config = AnimaConfig.get_singleton()
    # A property row that was never seeded cannot be on any stage, so nothing is blocked.
    blocker = Property.objects.filter(name=config.daily_regen_blocking_property_key).first()

    engaged_ids = set(
        CharacterEngagement.objects.values_list("character_id", flat=True),
    )
    # #2853: appetite holders (vampires, dhampir, Vulpi, Vesperi, shades) never
    # regenerate naturally — feeding and anima rituals are their only paths.
    from world.magic.services.appetites import appetite_holder_sheet_ids  # noqa: PLC0415

    appetite_ids = appetite_holder_sheet_ids()
    blocked_ids = (
        set(
            ConditionInstance.objects.filter(
                resolved_at__isnull=True,
                current_stage__properties=blocker,
            )
            .values_list("target_id", flat=True)
            .distinct(),
        )
        if blocker is not None
        else set()
    )
    # The level ``primary_class_level`` picks: the last row wins, primary before highest.
    levels = dict(
        CharacterClassLevel.objects.order_by("is_primary", "level").values_list(
            "character_id", "level"
        )
    )
    dying_ids = set(
        CharacterVitals.objects.filter(aging_death_ic_deadline__isnull=False).values_list(
            "character_sheet_id", flat=True
        )
    )

    examined = 0
    regenerated = 0
    engagement_blocked = 0
    condition_blocked = 0
    to_update = []
    missing_levels: set[int] = set()

    for row in CharacterAnima.objects.all():
        char_id = row.character_id
        changed = _recalculate_row(
            row,
            level=levels.get(char_id),
            dying=char_id in dying_ids,
            config=config,
            missing_levels=missing_levels,
        )

        if row.current < row.maximum:
            examined += 1
            if char_id in engaged_ids:
                engagement_blocked += 1
            elif char_id in blocked_ids:
                condition_blocked += 1
            elif char_id not in appetite_ids and _recover_share(row, config.daily_regen_percent):
                regenerated += 1
                changed = True
        if changed:
            to_update.append(row)

    # Bulk update all at once. The rows are the cached instances, so memory matches.
    if to_update:
        CharacterAnima.objects.bulk_update_with_reason(
            to_update,
            list(_MAXIMUM_COLUMNS),
            batch_size=1000,
            reason="issue #3817: intentional bulk write",
        )

    return AnimaRegenTickSummary(
        examined=examined,
        regenerated=regenerated,
        engagement_blocked=engagement_blocked,
        condition_blocked=condition_blocked,
    )
