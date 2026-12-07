"""Identification difficulty service (#1107 slice 5, Apostate's 2026-07-03 ruling).

A viewer can try to figure out who's really under a mask/disguise: an Identification check
(intellect + Investigation, seeded in ``world.seeds.investigation_checks``) rolled against the
target's disguise baseline, staged by familiarity. This module owns the **difficulty table**
(``identification_difficulty``) — pure computation, no ``perform_check`` call and no
``PersonaDiscovery`` write; those live in ``attempt_identification`` (#1107 Task 2).

Forms owns disguise data (``DisguiseKind``/``ConcealmentLevel``/``CharacterFormState``), so this
module lives here; it reads ``scenes`` (``Persona``/``active_persona_for_sheet``) and
``relationships`` (``CharacterRelationship``) read-only, per the FK-direction tenet (ADR-0010) —
those are the general primitives forms depends on, not the reverse. Imports of those apps are
lazy (function-local) to avoid a forms<->scenes import cycle at module load, matching
``world.forms.services.get_presented_appearance``'s existing convention.

All magnitudes below are PLACEHOLDER (pending playtest tuning), mirroring the tagging convention
in ``world.seeds.social_actions``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.gm_words import gm_word_difficulty
from world.forms.models import ConcealmentLevel, DisguiseKind
from world.forms.types import IdentificationOdds, IdentificationOutcome, IdentificationResult
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import DifficultyChoice
from world.societies.constants import FameTier

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.scenes.models import Persona, PersonaDiscovery

# --- Baseline difficulty (#1107 slice 5) — PLACEHOLDER magnitudes -----------------------------
#
# A mundane disguise, and a bare fake name, holds a difficulty word measured at the level of
# the character under it (#5405). A magical disguise keeps fixed points until #5424 decides
# what a cast sets. MAGICAL x FULL deliberately sits far past the rest: a fully-concealing
# magical illusion against a total stranger is meant to be unbeatable by this check alone (the
# illusion-piercing contest — perception vs. disguise / dispel — is the senior dev's domain,
# #1110 slice 3); familiarity/fame eases are what make an Identification attempt against it
# winnable at all.
_MUNDANE_WORD_BY_CONCEALMENT: dict[str, str] = {
    ConcealmentLevel.NONE: DifficultyChoice.EASY,
    ConcealmentLevel.DESCRIPTOR: DifficultyChoice.NORMAL,
    ConcealmentLevel.FULL: DifficultyChoice.HARD,
}
_MAGICAL_POINTS_BY_CONCEALMENT: dict[str, int] = {
    ConcealmentLevel.NONE: 45,
    ConcealmentLevel.DESCRIPTOR: 75,
    ConcealmentLevel.FULL: 100,
}

# A name-only mask (a TEMPORARY fake-name Persona with no physical overlay, #1127) — the wearer's
# face/body is unchanged, so a familiar glance can catch it. The easiest applicable word.
_MASK_FLOOR_WORD = DifficultyChoice.TRIVIAL

# Familiarity eases — subtracted from the baseline (Decision 2). Both apply and stack when both
# are true (an active relationship with a now-famous person eases on both counts).
# PLACEHOLDER combine rule: this module adds the two eases together. That's an implementer
# choice, not a spec mandate — contrast world.scenes.social_difficulty._exploitable_easing,
# which deliberately takes max() across its easing sources ("two exploitable conditions never
# stack"). Additive stacking here is unreviewed; revisit alongside the other PLACEHOLDER
# magnitudes during playtest tuning.
_ACTIVE_RELATIONSHIP_EASE = 20  # "I know this person" — a large, flat ease.
_FAME_TIER_EASE: dict[str, int] = {
    FameTier.NORMAL: 0,
    FameTier.TALKED_ABOUT: 5,
    FameTier.CELEBRITY: 10,
    FameTier.HOUSEHOLD_NAME: 15,
    FameTier.WORLD_FAMOUS: 20,
}

# Kit-quality bonus (#2249) — an additive baseline raise keyed off the applied
# disguise kit's QualityTier.stat_multiplier. A better kit is harder to see
# through (the mirror image of worn_quality_aggregate's perception-*bonus* use of
# the same field, world.mechanics.services:683-739). PLACEHOLDER scale:
# int(stat_multiplier * _KIT_QUALITY_SCALE) - _KIT_QUALITY_BASE, so a
# stat_multiplier of 1.0 (Common) adds 0, 1.5 (Fine) adds 5, 2.0 (Masterwork)
# adds 10. Consistent with the additive combine rule for familiarity eases
# above; revisit alongside the other PLACEHOLDER magnitudes during playtest
# tuning.
_KIT_QUALITY_SCALE = 10
_KIT_QUALITY_BASE = 10  # stat_multiplier of 1.0 → 0 bonus

# The ease a *correct* named guess applies (Decision 3) — exposed on IdentificationOdds but
# applied only by attempt_identification (#1107 Task 2), which alone knows the guess.
_GUESS_CORRECT_EASE = 15

# Past this many points beyond Harrowing (the hardest word), Identification is unrollable —
# auto-fail rather than waste a roll (Decision 4). Harrowing is read at the target's level.
AUTO_FAIL_GAP = 10
# The same point for a magical disguise, whose difficulty is fixed points.
_MAGICAL_AUTO_FAIL_POINTS = 100


def _presents_fake_name(target_character) -> bool:
    """Whether the target's currently active persona is a fake-name mask (no overlay needed)."""
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = target_character.character_sheet
    if sheet is None:
        return False
    try:
        persona = active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return False
    return persona.is_fake_name


def _baseline_difficulty(target_character) -> int | None:
    """The target's presentation baseline, or ``None`` when there's nothing to identify."""
    form_state = target_character.form_state_or_none
    if form_state is not None and form_state.active_fake_overlay_id is not None:
        concealment = form_state.active_fake_overlay.concealment_level
        if form_state.overlay_kind == DisguiseKind.MAGICAL:
            base = _MAGICAL_POINTS_BY_CONCEALMENT[concealment]
        else:
            base = _word_at_target(_MUNDANE_WORD_BY_CONCEALMENT[concealment], target_character)
        return base + _kit_quality_bonus(target_character)
    if _presents_fake_name(target_character):
        return _word_at_target(_MASK_FLOOR_WORD, target_character)
    return None


def _word_at_target(word: str, target_character) -> int:
    """``word`` in points at the level of the character under the disguise."""
    return gm_word_difficulty(word, get_character_path_level(target_character))


def _relationship_ease(viewer_sheet: CharacterSheet, target_sheet: CharacterSheet) -> int:
    """Ease from an active tie the viewer holds toward the person under the face.

    A tie counts when it is about the target's own face, or a face the viewer has linked to
    it; a tie with the mask itself says nothing about who wears it (#5403). Any of the
    viewer's faces may hold it, because knowing someone does not depend on what is worn.
    """
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import faces_known_as  # noqa: PLC0415

    try:
        true_persona = target_sheet.primary_persona
    except Persona.DoesNotExist:
        return 0
    holds_relationship = CharacterRelationship.objects.filter(
        source=viewer_sheet,
        target_persona_id__in=faces_known_as(viewer_sheet, true_persona),
        is_active=True,
    ).exists()
    return _ACTIVE_RELATIONSHIP_EASE if holds_relationship else 0


def _fame_ease(target_sheet: CharacterSheet) -> int:
    """Ease from the target's TRUE (PRIMARY) persona's fame_tier — famous faces are recognized
    even under a mask, regardless of which persona is currently active."""
    from world.scenes.models import Persona  # noqa: PLC0415

    try:
        true_persona = target_sheet.primary_persona
    except Persona.DoesNotExist:
        return 0
    return _FAME_TIER_EASE[true_persona.fame_tier]


def _kit_quality_bonus(target_character) -> int:
    """The additive baseline raise from a kit-crafted disguise (#2249).

    Reads the active overlay form's ``kit_instance.quality_tier.stat_multiplier``.
    Returns 0 when the overlay form has no kit (narratively-applied disguise —
    baseline unchanged, the spec's "existing narrative-only disguise flow is
    unaffected" requirement).
    """
    form_state = target_character.form_state_or_none
    overlay = form_state.active_fake_overlay if form_state is not None else None
    if overlay is None or overlay.kit_instance_id is None:
        return 0
    kit = overlay.kit_instance
    if kit is None or kit.quality_tier is None:
        return 0
    from decimal import Decimal  # noqa: PLC0415

    mult = Decimal(str(kit.quality_tier.stat_multiplier))
    return max(0, int(mult * _KIT_QUALITY_SCALE) - _KIT_QUALITY_BASE)


def presented_disguise_kind(target_character) -> str:
    """The ``DisguiseKind`` the target is presenting: the active overlay's kind, else MUNDANE.

    A target with no overlay and something to see through is wearing a bare fake name or
    another persona, which is a MUNDANE disguise.
    """
    form_state = target_character.form_state_or_none
    if form_state is not None and form_state.active_fake_overlay_id is not None:
        return form_state.overlay_kind or DisguiseKind.MUNDANE
    return DisguiseKind.MUNDANE


def disguise_sight_ease(viewer_sheet: CharacterSheet, kind: str) -> int:
    """The viewer's sight through this kind of disguise (#4396, #5337): her total on the
    ``disguise_sight`` target named for the kind, eased off the difficulty like familiarity.

    A bonus on the check, never a reveal (ruled 2026-11-29: "what the distinction buys you is a
    bonus to that check"), so a strong enough disguise still beats her. The sight is the one
    character's (#4413). A target staff have not authored reads as 0.
    """
    from world.mechanics.constants import DISGUISE_SIGHT_CATEGORY_NAME  # noqa: PLC0415
    from world.mechanics.levers import lever_total  # noqa: PLC0415

    return lever_total(viewer_sheet, DISGUISE_SIGHT_CATEGORY_NAME, kind)


def identification_difficulty(viewer_sheet: CharacterSheet, target_character) -> IdentificationOdds:
    """The Identification check's target difficulty for ``viewer_sheet`` vs. ``target_character``.

    Baseline comes from what the target is actively presenting (checked in this order):

    1. An active fake overlay (#1110) — keyed by ``DisguiseKind`` x ``ConcealmentLevel``.
    2. A name-only TEMPORARY mask persona with no overlay — the flat "mask floor".
    3. Neither — ``IdentificationOdds(applicable=False, ...)``: nothing to identify.

    Familiarity eases the baseline (Decision 2, both stack — PLACEHOLDER additive combine rule,
    see the comment above ``_ACTIVE_RELATIONSHIP_EASE``): an active ``CharacterRelationship``
    the viewer holds toward the sheet under the mask, and the ``fame_tier`` of the target's TRUE
    (PRIMARY) persona. The viewer's sight through the presented kind of disguise eases it too
    (``disguise_sight_ease``, #5337), added the same way. ``guess_ease`` is exposed, not applied — a
    caller subtracts it only when a named guess is correct (Decision 3). ``auto_fail=True``
    once the post-familiarity difficulty reaches ``AUTO_FAIL_GAP`` beyond Harrowing at the
    target's level (fixed points for a magical disguise) — a gap no roll can close
    (Decision 4). Only a magical disguise's difficulty is floored at 0: a mundane one may be
    below 0 at a low level (#5405).
    """
    baseline = _baseline_difficulty(target_character)
    if baseline is None:
        return IdentificationOdds(
            applicable=False,
            difficulty=0,
            auto_fail=False,
            baseline=0,
            familiarity_ease=0,
            guess_ease=0,
            kit_quality_bonus=0,
            sight_ease=0,
        )

    target_sheet = target_character.character_sheet
    familiarity_ease = 0
    if target_sheet is not None:
        familiarity_ease += _relationship_ease(viewer_sheet, target_sheet)
        familiarity_ease += _fame_ease(target_sheet)

    kind = presented_disguise_kind(target_character)
    sight_ease = disguise_sight_ease(viewer_sheet, kind)
    raw = baseline - familiarity_ease - sight_ease
    kit_bonus = _kit_quality_bonus(target_character)
    if kind == DisguiseKind.MAGICAL:
        difficulty = max(0, raw)
        auto_fail_points = _MAGICAL_AUTO_FAIL_POINTS
    else:
        difficulty = raw
        auto_fail_points = (
            _word_at_target(DifficultyChoice.HARROWING, target_character) + AUTO_FAIL_GAP
        )
    return IdentificationOdds(
        applicable=True,
        difficulty=difficulty,
        auto_fail=raw >= auto_fail_points,
        baseline=baseline,
        familiarity_ease=familiarity_ease,
        guess_ease=_GUESS_CORRECT_EASE,
        kit_quality_bonus=kit_bonus,
        sight_ease=sight_ease,
    )


# --- attempt_identification (#1107 Task 2) -----------------------------------------------------
#
# The check + PersonaDiscovery-write orchestrator. ``identification_difficulty`` above is pure
# computation (no roll, no write); this is where the roll happens and the ``PersonaDiscovery`` row
# gets written on success.

# The check-resolution spine's canonical "botch" threshold — mirrors
# world.magic.services.sanctum_install.CRITICAL_FAILURE_SUCCESS_LEVEL and world.combat.escalation's
# "<=-2 botch" convention: CheckOutcome.success_level at/below this is a Critical Failure (a botch),
# not a plain miss.
_BOTCH_SUCCESS_LEVEL = -2

# Player-facing copy. FAILURE and AUTO_FAIL deliberately share the exact same string (the oracle
# rule — a player must never be able to tell "you rolled and missed" apart from "this was never
# rollable"); see IdentificationResult.player_message and the dedicated indistinguishability test.
_FAILURE_MESSAGE = "You can't place who's really underneath — nothing about them gives it away."
_ALREADY_KNOWN_MESSAGE = "You already know exactly who this is."


def _success_message(true_name: str) -> str:
    return f"It clicks — that's unmistakably {true_name}."


def _botch_message(functionary_name: str) -> str:
    return f"You'd swear that's {functionary_name}... but you're wrong."


def _failure_result() -> IdentificationResult:
    return IdentificationResult(
        outcome=IdentificationOutcome.FAILURE, player_message=_FAILURE_MESSAGE
    )


def _auto_fail_result() -> IdentificationResult:
    return IdentificationResult(
        outcome=IdentificationOutcome.AUTO_FAIL, player_message=_FAILURE_MESSAGE
    )


def _already_known_result(
    existing: PersonaDiscovery, true_persona: Persona | None
) -> IdentificationResult:
    return IdentificationResult(
        outcome=IdentificationOutcome.ALREADY_KNOWN,
        revealed_name=true_persona.name if true_persona is not None else "",
        persona_discovery=existing,
        player_message=_ALREADY_KNOWN_MESSAGE,
    )


def _target_persona_pair(target_character) -> tuple[Persona | None, Persona | None]:
    """(presented, true) persona pair for ``target_character`` — what the viewer currently
    perceives them as, vs. who they really are (the TRUE/PRIMARY persona).

    ``(None, None)`` when the target has no ``CharacterSheet`` or is somehow missing its PRIMARY
    persona (a broken invariant elsewhere — ``attempt_identification`` degrades to a plain
    failure rather than propagate the crash into a check-resolution seam).
    """
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    target_sheet = target_character.character_sheet
    if target_sheet is None:
        return None, None
    try:
        presented = active_persona_for_sheet(target_sheet)
        true_persona = target_sheet.primary_persona
    except Persona.DoesNotExist:
        return None, None
    return presented, true_persona


def _target_difficulty(
    odds: IdentificationOdds, guess_name: str | None, true_persona: Persona | None, kind: str
) -> int:
    """``odds.difficulty``, eased by ``odds.guess_ease`` when ``guess_name`` case-insensitively
    names the target's TRUE persona (Decision 3). Clamped at 0 for a magical disguise."""
    guess_correct = (
        guess_name is not None
        and true_persona is not None
        and guess_name.strip().casefold() == true_persona.name.strip().casefold()
    )
    eased = odds.difficulty - (odds.guess_ease if guess_correct else 0)
    return max(0, eased) if kind == DisguiseKind.MAGICAL else eased


def _success_result(
    presented_persona: Persona, true_persona: Persona, viewer_sheet: CharacterSheet
) -> IdentificationResult:
    from world.scenes.services import record_persona_discovery  # noqa: PLC0415

    discovery = record_persona_discovery(presented_persona, true_persona, viewer_sheet)
    return IdentificationResult(
        outcome=IdentificationOutcome.SUCCESS,
        revealed_name=true_persona.name,
        persona_discovery=discovery,
        player_message=_success_message(true_persona.name),
    )


def _replayed_result(
    success_level: int,
    presented_persona: Persona,
    true_persona: Persona,
    viewer_sheet: CharacterSheet,
) -> IdentificationResult:
    """The stored roll told again (#5403, call 88).

    A repeat never names a new person: only a success names anyone, and it names the same
    character. A botch is told as a plain failure, because the name it gave is not stored
    and a second random one would be a new person.
    """
    if success_level > 0:
        return _success_result(presented_persona, true_persona, viewer_sheet)
    return _failure_result()


def _roll_outcome_result(
    result: CheckResult,
    presented_persona: Persona,
    true_persona: Persona,
    viewer_sheet: CharacterSheet,
) -> IdentificationResult:
    """SUCCESS / BOTCH_FAKE_ID / FAILURE from a resolved ``perform_check`` ``CheckResult``.

    SUCCESS writes (idempotently) the ``PersonaDiscovery`` row; a botch
    (``success_level <= _BOTCH_SUCCESS_LEVEL``) fake-IDs a random active Functionary — never a PC
    (the spec's oracle rule) — degrading to a plain ``FAILURE`` when none exists to blame.
    """
    from world.npc_services.functionaries import random_active_functionary  # noqa: PLC0415

    if result.success_level > 0:
        return _success_result(presented_persona, true_persona, viewer_sheet)
    if result.success_level <= _BOTCH_SUCCESS_LEVEL:
        functionary = random_active_functionary()
        if functionary is not None:
            return IdentificationResult(
                outcome=IdentificationOutcome.BOTCH_FAKE_ID,
                revealed_name=functionary.display_name,
                player_message=_botch_message(functionary.display_name),
            )
    return _failure_result()


def attempt_identification(
    viewer_character, target_character, guess_name: str | None = None
) -> IdentificationResult:
    """Roll an Identification check for ``viewer_character`` against ``target_character`` (#1107
    Task 2), writing a ``PersonaDiscovery`` row on success.

    A viewer gets one roll against a face (the persona and any kit disguise on it) per scene,
    or per day where there is no scene (#5403, call 88). The roll is stored as a
    ``LookResult``; a repeat replays it (``_replayed_result``) whatever name is guessed.

    Short-circuits BEFORE rolling in four cases (checked in this order):

    - ``ALREADY_KNOWN`` — the viewer already holds a ``PersonaDiscovery`` linking the target's
      currently-presented persona to their TRUE (PRIMARY) persona.
    - a target with nothing to identify (``odds.applicable is False``) degrades to ``FAILURE`` —
      a defensive fallback; ``IdentifyAction``'s prerequisites (#1107 Task 3) are the intended
      gate that keeps a caller from reaching this at all in that case.
    - ``AUTO_FAIL`` — ``identification_difficulty`` says the gap is unrollable (Decision 4); no
      roll is wasted, and this is player-indistinguishable from a plain ``FAILURE``.
    - a degenerate presented==true persona pair, checked AFTER the AUTO_FAIL check (Task 3
      review ruling 1b) — an overlay-only disguise that never swapped
      ``active_persona_for_sheet`` has nothing left to reveal even though the baseline it fed
      into ``identification_difficulty`` was rollable; degrades to ``FAILURE`` with no success
      message. Checked last (not first) so an overlay-only target that's ALSO past the
      auto-fail band still reports ``AUTO_FAIL`` — indistinguishable from any other
      auto-failing attempt — rather than being reclassified. Defense-in-depth —
      ``IdentifyAction``'s prerequisites (ruling 1a) are the primary gate that keeps normal
      play from reaching this rollable-but-degenerate case at all.

    Otherwise rolls ``perform_check`` against the seeded Identification ``CheckType``, easing the
    target difficulty when ``guess_name`` correctly names the target's TRUE persona (Decision 3,
    see ``_target_difficulty``), and resolves SUCCESS/BOTCH_FAKE_ID/FAILURE from the roll (see
    ``_roll_outcome_result``). SUCCESS writes the ``PersonaDiscovery`` via
    ``world.scenes.services.record_persona_discovery`` — the same writer
    ``world.clues.services`` uses for GM-authored piercing (#2120), so the pair-normalization
    logic isn't duplicated.
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.forms.constants import (  # noqa: PLC0415
        IDENTIFICATION_CHECK_TYPE_NAME,
        LookResultKind,
    )
    from world.forms.services.looks import look_key  # noqa: PLC0415 - looks imports this module
    from world.scenes.services import persona_discovery_between  # noqa: PLC0415

    viewer_sheet = viewer_character.character_sheet
    if viewer_sheet is None:
        return _failure_result()

    presented_persona, true_persona = _target_persona_pair(target_character)

    existing = persona_discovery_between(presented_persona, true_persona, viewer_sheet)
    if existing is not None:
        return _already_known_result(existing, true_persona)

    odds = identification_difficulty(viewer_sheet, target_character)
    if not odds.applicable:
        return _failure_result()
    if odds.auto_fail:
        return _auto_fail_result()

    # Ruling 1b (#1107 Task 3 review — closing the overlay-only degenerate-SUCCESS hole).
    # An overlay-only disguise doesn't swap active_persona_for_sheet (apply_disguise alone,
    # without create_mask, leaves the target presenting PRIMARY — see the Task 2 report's
    # documented concern), so presented == true is a degenerate pair: identification_difficulty
    # can still say there's a rollable, non-auto-fail baseline (from the overlay), but there is
    # genuinely no identity left to reveal. Guard BEFORE rolling so a "successful" roll can never
    # mint a no-op PersonaDiscovery or imply a reveal that isn't there. Placed AFTER the
    # AUTO_FAIL check on purpose: AUTO_FAIL already never rolls and never writes, so an
    # auto-failing overlay-only target (e.g. a magical FULL disguise against a stranger) stays
    # AUTO_FAIL — correctly indistinguishable from any other AUTO_FAIL — rather than being
    # reclassified as FAILURE by this guard. IdentifyAction's prerequisites (Task 3 ruling 1a,
    # actions/definitions/identification.py) are the primary gate that keeps normal play from
    # reaching this rollable-but-degenerate case at all; reusing the plain FAILURE/
    # applicable=False semantics here (the brief's "reuse applicable=False semantics" option,
    # rather than growing the outcome enum) both carries no success message and keeps the oracle
    # rule's FAILURE/AUTO_FAIL indistinguishability intact for free.
    # A target missing either persona is a broken invariant: nothing to link, so no roll.
    if presented_persona is None or true_persona is None or presented_persona.pk == true_persona.pk:
        return _failure_result()

    face = look_key(viewer_sheet, target_character.character_sheet)
    if face is None:
        return _failure_result()
    stored = face.stored(LookResultKind.IDENTIFY)
    if stored is not None:
        return _replayed_result(stored.success_level, presented_persona, true_persona, viewer_sheet)

    target_difficulty = _target_difficulty(
        odds, guess_name, true_persona, presented_disguise_kind(target_character)
    )
    check_type = CheckType.objects.get(name=IDENTIFICATION_CHECK_TYPE_NAME)
    result = perform_check_with_modifiers(
        viewer_character, check_type, target_difficulty=target_difficulty
    )
    kept, created = face.store(LookResultKind.IDENTIFY, result.success_level)
    if not created:
        # Another request kept a roll for this face first, so that roll is the answer.
        return _replayed_result(kept.success_level, presented_persona, true_persona, viewer_sheet)

    return _roll_outcome_result(result, presented_persona, true_persona, viewer_sheet)
