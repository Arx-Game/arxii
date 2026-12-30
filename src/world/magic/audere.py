"""Audere threshold configuration and lifecycle management."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from django.db import models, transaction
from evennia.objects.models import ObjectDB

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.stories.constants import ClimaxScope

logger = logging.getLogger(__name__)


class AudereThreshold(SharedMemoryModel):
    """Configuration for when Audere can be triggered and its effects.

    Expected to have a single row (global config). Modeled as a table
    for factory/test flexibility and admin editability.

    Audere requires all of:
    1. Runtime intensity at or above minimum_intensity_tier
    2. Active Soulfray condition at or above minimum_warp_stage
    3. A fight whose own intensity is at or above minimum_fight_intensity
    """

    objects = ArxSharedMemoryManager()

    minimum_intensity_tier = models.ForeignKey(
        "arxii.IntensityTier",
        on_delete=models.PROTECT,
        help_text="Runtime intensity must reach this tier for Audere to trigger.",
    )
    minimum_warp_stage = models.ForeignKey(
        "arxii.ConditionStage",
        on_delete=models.PROTECT,
        help_text="Soulfray must be at this stage or higher.",
    )
    control_per_stage_earlier = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Each this much runtime control lowers the Soulfray stage the Audere offer "
            "needs by one, never below the first stage. 0 turns this off."
        ),
    )
    check_level_bonus = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "While in this state, every check the character makes counts this many "
            "extra levels (5 points each, ADR-0166)."
        ),
    )
    intensity_bonus = models.IntegerField(
        help_text="Added to engagement.intensity_modifier when Audere activates.",
    )
    anima_pool_bonus = models.PositiveIntegerField(
        help_text="Temporary increase to CharacterAnima.maximum during Audere.",
    )
    surge_manifestation_text = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Broadcast to the room as a system EMIT when a character accepts the "
            "surge (#3451). Supports a {name} placeholder for the name of the "
            "persona worn. Blank = accepting stays room-silent."
        ),
    )
    reveal_framing_text = models.TextField(
        default="PLACEHOLDER reveal framing line, staff to author",
        blank=True,
        help_text=(
            "#4098: shown on the Audere offer and above the telnet reveal when the "
            "character has ultimates to reveal. Blank = no line."
        ),
    )
    deferred_death_text = models.TextField(
        default="PLACEHOLDER deferred-death line, staff to author",
        blank=True,
        help_text=(
            "#4098: shown to a character whose Soulfray has made death certain while "
            "Audere holds it off until the encounter ends."
        ),
    )
    sword_reveal_label = models.CharField(
        max_length=60,
        default="PLACEHOLDER Sword label",
        help_text="#4098: what players see for an undiscovered Sword ultimate.",
    )
    shield_reveal_label = models.CharField(
        max_length=60,
        default="PLACEHOLDER Shield label",
        help_text="#4098: what players see for an undiscovered Shield ultimate.",
    )
    crown_reveal_label = models.CharField(
        max_length=60,
        default="PLACEHOLDER Crown label",
        help_text="#4098: what players see for an undiscovered Crown ultimate.",
    )
    offer_title = models.CharField(
        max_length=120,
        default="PLACEHOLDER Audere offer title",
        help_text="#4101: heading of the Audere offer dialog.",
    )
    offer_strip_label = models.CharField(
        max_length=120,
        default="PLACEHOLDER Audere gate strip label",
        help_text="#4101: the pulsing strip that reopens the Audere offer.",
    )
    offer_body_text = models.TextField(
        default="PLACEHOLDER Audere offer line at intensity {intensity}",
        help_text="#4101: the offer's opening line. {intensity} = the fired intensity.",
    )
    audere_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "The condition template that IS Audere (#4739). Accepting the offer applies "
            "it and every Audere rule finds it through this field, so renaming the "
            "template changes nothing. The Required content dashboard flags it unset."
        ),
    )
    audere_majora_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "The condition template that IS Audere Majora (#4739). Accepting a crossing "
            "applies it and every Audere Majora rule finds it through this field. The "
            "Required content dashboard flags it unset."
        ),
    )
    minimum_fight_intensity = models.PositiveSmallIntegerField(
        default=20,
        help_text=(
            "How intense the fight itself must be before it offers Audere or Audere Majora. "
            "Dramatic moments and what the fight decides add up to it. Nothing one "
            "character does, giving in to a resonance included, counts."
        ),
    )
    episode_climax_intensity = models.PositiveSmallIntegerField(
        default=5,
        help_text="Where the fight that decides an episode starts from.",
    )
    chapter_climax_intensity = models.PositiveSmallIntegerField(
        default=10,
        help_text="Where the fight that decides a chapter starts from.",
    )
    story_climax_intensity = models.PositiveSmallIntegerField(
        default=14,
        help_text="Where the fight that decides the whole story starts from.",
    )
    climax_intensity_per_severity = models.PositiveSmallIntegerField(
        default=1,
        help_text=(
            "A deciding fight also starts this much higher for each point of severity of "
            "the stakes the story has already played out (Setback 1 to Removal 5)."
        ),
    )
    # Deprecated: no longer used by Soulfray severity calculation (Scope #3).
    # Audere naturally drives high Soulfray via intensity boost. Can be removed.
    warp_multiplier = models.PositiveIntegerField(
        default=2,
        help_text="Soulfray severity increment multiplier during Audere (deprecated field name).",
    )

    class Meta:
        verbose_name = "Audere Threshold"
        verbose_name_plural = "Audere Thresholds"

    def __str__(self) -> str:
        return (
            f"Audere: tier≥{self.minimum_intensity_tier}, "
            f"warp≥{self.minimum_warp_stage}, "
            f"+{self.intensity_bonus} intensity"
        )

    def climax_intensity(self, climax: ClimaxScope) -> int:
        """Where a fight that decides ``climax`` starts from."""
        from world.stories.constants import ClimaxScope

        return {
            ClimaxScope.EPISODE: self.episode_climax_intensity,
            ClimaxScope.CHAPTER: self.chapter_climax_intensity,
            ClimaxScope.STORY: self.story_climax_intensity,
        }[climax]

    def label_for_category(self, category: str) -> str:
        """The authored reveal label for a RoleArchetype value (#4098 decision 14)."""
        from world.covenants.constants import RoleArchetype

        labels = {
            RoleArchetype.SWORD: self.sword_reveal_label,
            RoleArchetype.SHIELD: self.shield_reveal_label,
            RoleArchetype.CROWN: self.crown_reveal_label,
        }
        return labels[RoleArchetype(category)]


class AbstractPendingOffer(SharedMemoryModel):
    """Shared skeleton for poll-able offer rows (Audere #873, Audere Majora #543).

    Concrete subclasses own the character_sheet FK (to preserve per-model
    related_names) and the one-pending-per-character constraint.
    """

    fired_intensity = models.PositiveIntegerField(
        help_text="Runtime intensity of the cast that opened the gate.",
    )
    soulfray_stage_order = models.PositiveSmallIntegerField(
        help_text="Soulfray stage order at fire time (display snapshot).",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class PendingAudereOffer(AbstractPendingOffer):
    """A poll-able Audere offer awaiting the player's accept/decline (#873).

    Created by ``maybe_create_audere_offer`` when the eligibility gate opens
    during a cast; deleted on respond, on staleness, or at encounter cleanup.
    Advisory text is never stored — it is computed at serialization time so the
    corruption warning is always current.
    """

    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="audere_offers",
    )
    fired_control = models.IntegerField(
        default=0,
        help_text=(
            "Runtime control of the cast that opened the gate, so the re-check on "
            "accept asks for the same Soulfray stage the cast did (#4740)."
        ),
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["character_sheet"],
                name="one_pending_audere_per_character",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"PendingAudereOffer(sheet={self.character_sheet_id}, intensity={self.fired_intensity})"
        )


def audere_condition_id() -> int | None:
    """Primary key of the condition template that IS Audere, or ``None`` when unset.

    Read from ``AudereThreshold.audere_condition`` (#4739), so renaming the template
    changes nothing. ``None`` means no threshold row or an unset field (the Required
    content dashboard flags it). Guard on ``None`` before filtering a nullable column
    by it: ``filter(x_id=None)`` is ``IS NULL`` and matches every unset row. An
    ``__in`` list drops ``None`` safely.
    """
    threshold = AudereThreshold.objects.cached_singleton()
    return None if threshold is None else threshold.audere_condition_id


def audere_majora_condition_id() -> int | None:
    """Primary key of the condition template that IS Audere Majora, or ``None`` when unset.

    Read from ``AudereThreshold.audere_majora_condition`` (#4739); same contract as
    ``audere_condition_id()``.
    """
    threshold = AudereThreshold.objects.cached_singleton()
    return None if threshold is None else threshold.audere_majora_condition_id


@dataclass
class AudereOfferResult:
    """Result of an Audere offer decision."""

    accepted: bool
    intensity_bonus_applied: int = 0
    anima_pool_expanded_by: int = 0
    advisory_text: str = ""


def _check_intensity_gate(runtime_intensity: int, minimum_tier_threshold: int) -> bool:
    """Return True if runtime intensity resolves to a tier at or above minimum.

    Mathematically equivalent to ``runtime_intensity >= minimum_tier_threshold``:
    the resolved tier is the max IntensityTier whose threshold <= runtime_intensity,
    and that tier's threshold >= minimum iff runtime_intensity >= minimum.
    The IntensityTier ladder query is therefore unnecessary.
    """
    return runtime_intensity >= minimum_tier_threshold


def fight_has_peaked(character: ObjectDB, threshold: AudereThreshold | None) -> bool:
    """Whether what ``character`` is engaged in is intense enough for Audere or its Majora.

    Only a fight has an intensity of its own; any other engagement counts 0.
    """
    from world.combat.escalation import fight_intensity
    from world.combat.spectacle import encounter_for_character
    from world.mechanics.engagement import CharacterEngagement

    if threshold is None:
        return False
    if not CharacterEngagement.objects.filter(character_id=character.pk).exists():
        return False
    encounter = encounter_for_character(character)
    intensity = fight_intensity(encounter, threshold) if encounter is not None else 0
    return intensity >= threshold.minimum_fight_intensity


def _control_lowered_stage(threshold: AudereThreshold, runtime_control: int) -> tuple[int, int]:
    """The Soulfray ``stage_order`` this cast's Audere offer needs, and how many stages
    control lowered it (#4740, decision 6).

    Each full ``control_per_stage_earlier`` of runtime control steps the threshold's
    ``minimum_warp_stage`` back one stage on the actual Soulfray ladder (stage orders
    need not be contiguous), never below the first stage. A step of 0 turns this off,
    and negative control lowers nothing. The ladder is read only when control actually
    lowers the requirement (one query).
    """
    from world.magic.services.soulfray import soulfray_stages

    authored = threshold.minimum_warp_stage.stage_order
    step = threshold.control_per_stage_earlier
    if not step or runtime_control <= 0:
        return authored, 0
    steps_earlier = runtime_control // step
    if not steps_earlier:
        return authored, 0
    orders = list(
        soulfray_stages().filter(stage_order__lte=authored).values_list("stage_order", flat=True)
    )
    if not orders:
        return authored, 0
    authored_index = len(orders) - 1
    index = max(0, authored_index - steps_earlier)
    return orders[index], authored_index - index


def required_stage_order(threshold: AudereThreshold, runtime_control: int) -> int:
    """The Soulfray ``stage_order`` this cast's Audere offer needs (#4740, decision 6).

    See ``_control_lowered_stage``: control steps the authored stage back along the
    Soulfray ladder, one stage per full ``control_per_stage_earlier``, never below the
    first stage.
    """
    return _control_lowered_stage(threshold, runtime_control)[0]


def stages_lowered_by_control(threshold: AudereThreshold, runtime_control: int) -> int:
    """How many Soulfray stages ``runtime_control`` took off the offer's requirement.

    0 when control lowered nothing. The offer surfaces tell the player about it.
    """
    return _control_lowered_stage(threshold, runtime_control)[1]


def control_lowered_line(stages_lowered: int) -> str:
    """The line that tells the player control lowered the stage; '' when it did not.

    The web dialog renders the same sentence from ``stages_lowered_by_control``.
    """
    if stages_lowered <= 0:
        return ""
    if stages_lowered == 1:
        amount = "one Soulfray stage"
    else:
        amount = f"{stages_lowered} Soulfray stages"
    return f"Your control lets you break through {amount} earlier than usual."


def _evaluate_audere_gates(
    character: ObjectDB,
    runtime_intensity: int,
    threshold: AudereThreshold,
    runtime_control: int = 0,
) -> int | None:
    """Run all Audere eligibility gates cheapest-first.

    Returns the resolved Soulfray ``stage_order`` when every gate passes,
    or ``None`` as soon as any gate fails. Gates are ordered cheapest-first so
    the common case (cast below the intensity gate) short-circuits before any
    query beyond the threshold fetch the caller already made.

    Gates:
    1. Intensity — zero-query arithmetic (runtime_intensity >= minimum tier)
    2. Soulfray — 1 query (ConditionInstance + current_stage), at the stage
       ``required_stage_order`` asks for given ``runtime_control`` (+1 query when
       control lowers it)
    3. Already-in-Audere — 1 exists() query
    4. The fight's own intensity (``fight_has_peaked``)
    """
    from world.conditions.models import ConditionInstance
    from world.magic.services.soulfray import soulfray_condition_id

    if not _check_intensity_gate(runtime_intensity, threshold.minimum_intensity_tier.threshold):
        return None

    soulfray_instance = (
        ConditionInstance.objects.filter(
            target=character,
            condition_id=soulfray_condition_id(),
        )
        .select_related("current_stage")
        .first()
    )
    if soulfray_instance is None or soulfray_instance.current_stage is None:
        return None
    stage_order = soulfray_instance.current_stage.stage_order
    if stage_order < required_stage_order(threshold, runtime_control):
        return None

    audere_id = audere_condition_id()
    if audere_id is None:
        return None
    if ConditionInstance.objects.filter(target=character, condition_id=audere_id).exists():
        return None

    if not fight_has_peaked(character, threshold):
        return None

    return stage_order


def check_audere_eligibility(
    character: ObjectDB, runtime_intensity: int, runtime_control: int = 0
) -> bool:
    """Check whether a character meets all gates for Audere activation.

    Five gates -- all must be true:
    1. AudereThreshold config exists
    2. Runtime intensity resolves to a tier at or above the threshold's minimum
    3. Character has an active Soulfray at the required stage or higher (high
       ``runtime_control`` can lower the required stage, see ``required_stage_order``)
    4. Character has a CharacterEngagement
    5. Character is NOT already in Audere
    """
    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is None:
        return False
    return (
        _evaluate_audere_gates(character, runtime_intensity, threshold, runtime_control) is not None
    )


def corruption_advisory_for_character(character: ObjectDB) -> str:
    """Return a character-loss advisory string if the character has corruption at stage 3+.

    Returns an empty string when no advisory is warranted (no corruption at warning stages).
    Per spec §3.5: at stage 3+ the advisory must contain the explicit phrase "character loss".
    """
    from world.conditions.models import ConditionInstance

    instances = ConditionInstance.objects.filter(
        target=character,
        condition__corruption_resonance__isnull=False,
        current_stage__stage_order__gte=3,
    ).select_related("condition__corruption_resonance", "current_stage")
    resonance_names = [
        i.condition.corruption_resonance.name
        for i in instances
        if i.condition.corruption_resonance is not None
    ]
    if not resonance_names:
        return ""
    names = ", ".join(resonance_names)
    return (
        f"Entering Audere will accelerate corruption on {names} — "
        "character loss is possible if accumulated corruption advances to terminal stage."
    )


def audere_check_level_bonus(character: ObjectDB) -> int:
    """Extra effective levels this character's checks count while in Audere (#4147).

    Audere Majora's own bonus replaces Audere's while the Majora condition holds. The
    Majora threshold is the one whose ``boundary_level`` the character crossed at, i.e.
    the highest ``boundary_level`` at or below their current level. Zero outside both.
    """
    from world.conditions.models import ConditionInstance
    from world.magic.audere_majora import AudereMajoraThreshold

    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is None:
        return 0
    majora_id = threshold.audere_majora_condition_id
    held = set(
        ConditionInstance.objects.filter(
            target=character,
            condition_id__in=[threshold.audere_condition_id, majora_id],
        ).values_list("condition_id", flat=True)
    )
    if not held:
        return 0
    if majora_id is not None and majora_id in held:
        from world.progression.services.skill_development import (
            get_character_path_level,
        )

        majora = (
            AudereMajoraThreshold.objects.filter(
                boundary_level__lte=get_character_path_level(character)
            )
            .order_by("-boundary_level")
            .first()
        )
        if majora is not None:
            return majora.check_level_bonus
    return threshold.check_level_bonus


def offer_audere(character: ObjectDB, *, accept: bool) -> AudereOfferResult:
    """Process a player's Audere offer decision.

    If declined, returns immediately. If accepted, applies the Audere condition
    and grants intensity/anima bonuses within a transaction.
    """
    from world.combat.constants import SpectacleKind
    from world.conditions.services import apply_condition
    from world.magic.models import CharacterAnima
    from world.mechanics.engagement import CharacterEngagement

    advisory = corruption_advisory_for_character(character)

    if not accept:
        return AudereOfferResult(accepted=False, advisory_text=advisory)

    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is None or threshold.audere_condition is None:
        return AudereOfferResult(accepted=False, advisory_text=advisory)

    audere_template = threshold.audere_condition

    with transaction.atomic():
        from world.magic.services.anima import anima_is_lost
        from world.magic.services.ultimates import clear_readied_ultimate

        # A stale pick from an Audere that ended abnormally must not hide this reveal.
        # A sheet-less character (NPC) never has a readied pick to clear.
        sheet = character.character_sheet
        if sheet is not None:
            clear_readied_ultimate(sheet)

        # Apply Audere condition
        apply_condition(target=character, condition=audere_template)

        # Boost engagement intensity modifier
        engagement = CharacterEngagement.objects.select_for_update().get(
            character_id=character.pk,
        )
        engagement.intensity_modifier += threshold.intensity_bonus
        engagement.save(update_fields=["intensity_modifier"])

        # Expand anima pool
        anima = CharacterAnima.objects.select_for_update().get(character_id=character.pk)
        anima.pre_audere_maximum = anima.maximum
        # A dying character has no anima, so Audere adds none (#5664).
        dying = sheet is not None and anima_is_lost(sheet)
        anima_bonus = 0 if dying else threshold.anima_pool_bonus
        anima.maximum += anima_bonus
        anima.save(update_fields=["pre_audere_maximum", "maximum"])

    _announce_surge(character, threshold)
    shake_witnesses(character, SpectacleKind.AUDERE_ENTRY, display_name="surge into Audere")

    return AudereOfferResult(
        accepted=True,
        intensity_bonus_applied=threshold.intensity_bonus,
        anima_pool_expanded_by=anima_bonus,
        advisory_text=advisory,
    )


def shake_witnesses(character: ObjectDB, kind: str, *, display_name: str) -> None:
    """Shake the enemy witnesses of a display in the character's encounter (#4147).

    Deferred to commit. A no-op for a character with no sheet. Outside a combat engagement
    there is nobody to shake, and the display kindles everyone in the character's room
    (#5618).
    """
    from world.combat.spectacle import (
        apply_spectacle,
        deliver_spectacle,
        encounter_for_character,
    )

    sheet = character.character_sheet
    if sheet is None:
        return
    encounter = encounter_for_character(character)
    if encounter is None:
        _kindle_display_in_room(character)
        return

    def _shake() -> None:
        # Atomic so a failure part-way leaves no half-applied morale or records behind.
        with transaction.atomic():
            deliver_spectacle(
                encounter,
                apply_spectacle(
                    encounter=encounter, caster_sheet=sheet, kind=kind, display_name=display_name
                ),
            )

    # Only once the acceptance/crossing has committed, so a rolled-back one posts nothing;
    # robust=True logs a failure here without undoing what already committed.
    transaction.on_commit(_shake, robust=True)


def _kindle_display_in_room(character: ObjectDB) -> None:
    """A great display outside a fight kindles everyone in the room, on commit (#5618).

    A concealed character's display is told to nobody, so only they are kindled by it.
    """
    from world.conditions.services import is_concealed
    from world.covenants.perks.constants import Situation
    from world.magic.services.kindling_moments import kindle_situation, sheets_in_room

    def _kindle() -> None:
        with transaction.atomic():
            sheets = (
                [character.sheet_data]
                if is_concealed(character)
                else sheets_in_room(character.location)
            )
            kindle_situation(sheets, Situation.GREAT_DISPLAY)

    transaction.on_commit(_kindle, robust=True)


def _announce_surge(character: ObjectDB, threshold: AudereThreshold) -> None:
    """Prompt the scene's GMs with the surge, or emit the authored line as today.

    The line is the character's prepared surge text, else the threshold's
    ``surge_manifestation_text`` (#3451), with ``{name}`` substituted. With no GM
    and a blank line, accepting stays room-silent exactly as before (#4101).

    The subject exclusion (the surging character is never addressed about their
    own surge) now lives inside ``route_narratable_event`` itself (#4101 fix
    round 2, ruling R7-1) -- this just calls the plain candidate path (no
    ``candidates=``).

    ``offer_audere`` calls this from OUTSIDE its own ``transaction.atomic()``
    block, but ``resolve_audere_offer`` wraps the whole accept in ITS OWN outer
    ``transaction.atomic()`` -- so this still runs nested inside a nearly-done
    transaction. The scene lookup and ``route_narratable_event`` call run inside
    their own ``transaction.atomic()`` here (#4101 fix round 2, ruling R7-2):
    that's the savepoint that actually contains a ``DatabaseError`` -- on
    Postgres, an unguarded failure here would abort the WHOLE enclosing
    transaction, and the fallback ``_deliver()`` would then raise too, even
    though it's the RECOVERY path, which would also lose the real Audere
    acceptance (condition/engagement/anima already written) that transaction
    was about to commit. ``_deliver()`` runs exactly ONCE, outside the
    try/except, keyed on whether ``route_narratable_event`` actually produced
    any prompts.
    """
    from django.db import DatabaseError

    from world.gm.constants import GMPromptKind
    from world.gm.prompt_services import route_narratable_event
    from world.gm.types import NarratableEvent
    from world.magic.services.prepared_text import resolve_surge_text
    from world.scenes.interaction_services import broadcast_scene_emit
    from world.scenes.models import Persona, Scene
    from world.scenes.services import active_persona_for_sheet

    sheet = character.character_sheet
    surge = resolve_surge_text(sheet, threshold)
    try:
        name = active_persona_for_sheet(character.sheet_data).name
    except (AttributeError, Persona.DoesNotExist):
        return  # broadcast_scene_emit would no-op on the same condition
    text = surge.text.replace("{name}", name)

    def _deliver() -> None:
        if text:
            broadcast_scene_emit(character, text)

    if sheet is None:
        _deliver()
        return
    try:
        with transaction.atomic():
            scene = Scene.objects.active_for_room(character.location).first()
            prompts = route_narratable_event(
                NarratableEvent(
                    kind=GMPromptKind.AUDERE_SURGE,
                    scene=scene,
                    character_sheet=sheet,
                    room_text=text,
                    prepared_for_character=surge.prepared,
                ),
            )
    except DatabaseError:
        logger.exception(
            "Audere surge routing failed to create GM prompts for sheet %s; "
            "delivering unprompted instead (#4101).",
            sheet.pk,
        )
        prompts = []
    if not prompts:
        _deliver()


def end_audere(character: ObjectDB) -> None:
    """End Audere for a character, reverting all bonuses.

    The caller must guarantee Audere is active on ``character`` (typically by
    pre-filtering on an actual ConditionInstance, as ``cleanup_completed_encounter``
    does). This function does not check for an active Audere condition before
    reverting the engagement intensity modifier and anima pool — calling it
    without an active Audere condition would silently corrupt engagement state.
    """
    from world.conditions.services import remove_condition
    from world.magic.models import CharacterAnima
    from world.mechanics.engagement import CharacterEngagement

    threshold = AudereThreshold.objects.cached_singleton()
    audere_template = None if threshold is None else threshold.audere_condition
    if audere_template is None:
        return

    with transaction.atomic():
        from world.magic.services.ultimates import clear_readied_ultimate

        # Remove condition
        remove_condition(character, audere_template)

        sheet = character.character_sheet
        if sheet is not None:
            clear_readied_ultimate(sheet)

        # Revert engagement intensity modifier
        if threshold is not None:
            engagement = (
                CharacterEngagement.objects.select_for_update()
                .filter(character_id=character.pk)
                .first()
            )
            if engagement is not None:
                engagement.intensity_modifier -= threshold.intensity_bonus
                engagement.save(update_fields=["intensity_modifier"])

        # Revert anima pool
        anima = CharacterAnima.objects.select_for_update().filter(character_id=character.pk).first()
        if anima is not None and anima.pre_audere_maximum is not None:
            anima.maximum = anima.pre_audere_maximum
            anima.current = min(anima.current, anima.maximum)
            anima.pre_audere_maximum = None
            anima.save(update_fields=["maximum", "current", "pre_audere_maximum"])

    # A self she took on by choosing its card in the reveal drops away with Audere when it
    # reverts on its own (#4731).
    if sheet is not None:
        from world.forms.services import revert_audere_alternate_self

        revert_audere_alternate_self(sheet)


def maybe_create_audere_offer(
    character: ObjectDB,
    runtime_intensity: int,
    *,
    runtime_control: int = 0,
    sheet: CharacterSheet | None = None,
) -> PendingAudereOffer | None:
    """Persist a poll-able offer when the Audere gate opens for this cast.

    Returns None (no row) for NPCs without a CharacterSheet or when any
    eligibility gate fails. Idempotent: repeated qualifying casts update the
    single row per character (update_or_create).

    Accepts an optional ``sheet`` kwarg to avoid re-fetching the CharacterSheet
    when the caller already has it (e.g. the Step 8c cast hook). When omitted,
    falls back to fetching it.
    """
    from world.character_sheets.models import CharacterSheet

    if sheet is None:
        sheet = CharacterSheet.objects.filter(character=character).first()
    if sheet is None:
        return None

    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is None:
        return None

    stage_order = _evaluate_audere_gates(character, runtime_intensity, threshold, runtime_control)
    if stage_order is None:
        return None

    offer, _created = PendingAudereOffer.objects.update_or_create(
        character_sheet=sheet,
        defaults={
            "fired_intensity": runtime_intensity,
            "fired_control": runtime_control,
            "soulfray_stage_order": stage_order,
        },
    )
    return offer


def resolve_audere_offer(offer_id: int, *, accept: bool) -> AudereOfferResult:
    """Resolve a pending Audere offer: accept or decline, then delete the row.

    Two-phase (mirrors perform_sineating in services/sineating.py):
    a plain lookup + staleness re-validation run OUTSIDE any transaction so a
    stale row can be deleted without leaving ghosts; the actual resolution
    re-fetches with select_for_update inside transaction.atomic(). A re-fetch
    miss (a concurrent respond won the race) raises AudereOfferNotFoundError.
    """
    from world.magic.exceptions import AudereOfferNotFoundError, AudereOfferStaleError

    offer = PendingAudereOffer.objects.filter(pk=offer_id).first()
    if offer is None:
        raise AudereOfferNotFoundError

    character = offer.character_sheet.character
    if not check_audere_eligibility(character, offer.fired_intensity, offer.fired_control):
        offer.delete()
        raise AudereOfferStaleError

    with transaction.atomic():
        locked = PendingAudereOffer.objects.select_for_update().filter(pk=offer_id).first()
        if locked is None:
            raise AudereOfferNotFoundError
        result = offer_audere(character, accept=accept)
        locked.delete()
    return result
