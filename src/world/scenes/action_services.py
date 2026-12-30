"""Service functions for scene action requests and consent flow."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from contextvars import ContextVar
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from actions.constants import ActionCategory, ActionTargetType
from actions.services import (
    spend_or_defer_condition_uses,
    start_action_resolution,
    start_resisted_action_resolution,
)
from world.checks.display import pool_rows
from world.checks.services import difficulty_points
from world.checks.theater import deliver_wheel
from world.checks.types import ResolutionContext
from world.fatigue.constants import EffortLevel
from world.magic.services.place_conditions import tell_deferred_place_resists
from world.mechanics.meters import keys as meter_keys
from world.mechanics.reactions import tell_recorded_rolls_to_non_web
from world.progression.models import KudosSourceCategory
from world.progression.models.kudos import KudosDifficultyWeight
from world.progression.services.engagement import accrue
from world.scenes.action_constants import (
    DIFFICULTY_BAND_STEP,
    RESIST_FATIGUE_BASE,
    ActionDelivery,
    ActionRequestStatus,
    ConsentDecision,
    DifficultyChoice,
)
from world.scenes.action_models import (
    SceneActionPullDeclaration,
    SceneActionRequest,
    SceneActionTarget,
    ScenePullThread,
)
from world.scenes.action_resolvers import get_resolver
from world.scenes.boon_services import BOON_ACTION_KEYS
from world.scenes.constants import InteractionMode
from world.scenes.interaction_services import (
    create_interaction,
    deliver_outcome_interaction,
    write_target_personas,
)
from world.scenes.models import Interaction, Persona, Scene
from world.scenes.place_services import current_place_for, kept_place_for
from world.scenes.real_person import player_tenure_behind
from world.scenes.request_prompts import tell_waiting_target
from world.scenes.types import EnhancedSceneActionResult, SocialPullRolls

CustomActionResolver = Callable[["SceneActionRequest"], "EnhancedSceneActionResult | None"]
CUSTOM_ACTION_RESOLVERS: dict[str, CustomActionResolver] = {}


def _maybe_fire_decisive(
    action_request: SceneActionRequest,
    result: EnhancedSceneActionResult,
) -> None:
    """Fire any pending DecisiveCheckMarker after a social check resolves (#1748)."""
    from world.scenes.decisive_check_services import maybe_fire_decisive_check  # noqa: PLC0415

    main = result.action_resolution.main_result
    if main is None:
        return
    maybe_fire_decisive_check(
        scene=action_request.scene,
        check_outcome=main.check_result.outcome,
        initiator_sheet=action_request.initiator_persona.character_sheet,
        target_persona=action_request.target_persona,
    )


def register_custom_action_resolver(action_key: str, resolver: CustomActionResolver) -> None:
    """Register a function that resolves a consent request bypassing the ActionTemplate path."""
    CUSTOM_ACTION_RESOLVERS[action_key] = resolver


def _describe_treatment_outcome(
    helper_persona: Persona,
    target_persona: Persona,
    treatment: TreatmentTemplate,
    target_effect: ConditionInstance | PendingAlteration | None,
    outcome: TreatmentOutcome,
) -> str:
    """Render a short IC description of what treatment produced."""
    # Names are sourced from the participating personas; target_effect is kept
    # in the signature for caller symmetry with perform_treatment.
    _ = target_effect
    helper_name = helper_persona.name
    target_name = target_persona.name
    lines = [f"{helper_name} applies {treatment.name} to {target_name}."]
    if outcome.target_resolved:
        lines.append("The condition is lifted.")
    elif outcome.effect_applied:
        lines.append("The treatment takes hold.")
    elif outcome.helper_backlash_applied:
        lines.append("The treatment backfires.")
    else:
        lines.append("The treatment has no effect.")
    return " ".join(lines)


#: The pk of the treat request being resolved right now; None outside its resolution.
_RESOLVING_TREATMENT_REQUEST: ContextVar[int | None] = ContextVar(
    "resolving_treatment_request", default=None
)


def settle_treatment_requests_for_condition(instance: ConditionInstance) -> None:
    """Settle every treat request aimed at ``instance`` before play deletes it (#4475).

    A request still open (pending or accepted) is expired, because the wound it offered
    to treat is gone and there is nothing left to resolve it against. Every request, open
    or resolved, gets its template and name snapshot filled in if the save-time snapshot
    missed it (rows the previous release wrote carry none), so the history still says
    what was treated once the instance row is gone. Each request also drops its link
    here: the database nulls the column, and the cached request must match it, because
    a treatment that makes someone Fortified deletes the condition its own request is
    still resolving (#3771).
    """
    open_statuses = (ActionRequestStatus.PENDING, ActionRequestStatus.ACCEPTED)
    lapsed: list[SceneActionRequest] = []
    resolving = _RESOLVING_TREATMENT_REQUEST.get()
    for request in SceneActionRequest.objects.filter(target_condition_instance=instance):
        fields: list[str] = []
        if not request.target_condition_name:
            request.target_condition_template = instance.condition
            request.target_condition_name = instance.condition.name
            fields += ["target_condition_template", "target_condition_name"]
        # The request being resolved keeps its status for its own resolution to set. A request
        # that names a wound outlives its condition: the wound can still be mended (#5436).
        if (
            request.pk != resolving
            and request.target_wound_id is None
            and request.status in open_statuses
        ):
            if request.status == ActionRequestStatus.PENDING:
                lapsed.append(request)
            request.status = ActionRequestStatus.EXPIRED
            fields.append("status")
        request.target_condition_instance = None
        if fields:
            request.save(update_fields=fields)
    # A request still pending belongs to a healer who has not been answered: tell them it
    # lapsed. The request being resolved is the very treatment now settling the wound (#5363).
    from world.magic.services.condition_application import (  # noqa: PLC0415
        tell_treatment_message,
    )

    for request in lapsed:
        tell_treatment_message(
            request.initiator_persona.character_sheet,
            f"{request.target_persona.name}'s {request.target_condition_name} is gone, "
            "so your offer to treat it has ended.",
        )


def _resolve_treatment_request(
    action_request: SceneActionRequest,
) -> EnhancedSceneActionResult | None:
    """Resolve a treat_condition request by calling perform_treatment.

    Treatment carries its own check/cost/reduction logic, so it bypasses the
    ActionTemplate resolution chain entirely. No technique drives this path: a mundane
    treatment (first aid) heals a wound at first aid's own share,
    ``FIRST_AID_MEND_FRACTION``, while a magical one (``is_magical_treatment``: it costs
    anima or resonance, or needs a bond) keeps the never-to-full ceiling (#4600).
    The result is recorded as a regular scene interaction on the request and the
    function returns None because there is no PendingActionResolution to hand back
    to the SCENE_ADAPTIVE pipeline.
    The row is delivered live on commit (#3807) via ``deliver_outcome_interaction``.
    """
    from world.conditions.services import (  # noqa: PLC0415
        is_magical_treatment,
        perform_treatment,
    )
    from world.vitals.constants import FIRST_AID_MEND_FRACTION  # noqa: PLC0415

    treatment = action_request.treatment
    target_effect = action_request.target_condition_instance
    if target_effect is None:
        target_effect = action_request.target_pending_alteration
        if target_effect is None and action_request.target_wound_id is None:
            msg = "Treatment request has no target effect."
            raise ValueError(msg)

    # A treatment that clears a place condition deletes it, which settles every request aimed
    # at it: this one is named so it is not read as another healer's lapsed offer (#5363).
    token = _RESOLVING_TREATMENT_REQUEST.set(action_request.pk)
    try:
        outcome = perform_treatment(
            helper_sheet=action_request.initiator_persona.character_sheet,
            target_sheet=action_request.target_persona.character_sheet,
            scene=action_request.scene,
            treatment=treatment,
            target_effect=target_effect,
            bond_thread=action_request.thread_used,
            mend_cap_fraction=None if is_magical_treatment(treatment) else FIRST_AID_MEND_FRACTION,
            mend_wound_target=action_request.target_wound,
        )
    finally:
        _RESOLVING_TREATMENT_REQUEST.reset(token)

    # #5124: treating someone is an aid, scaled by the treatment's own roll.
    from world.magic.constants import KindlingActKind  # noqa: PLC0415
    from world.magic.services.kindling import (  # noqa: PLC0415
        act_label,
        award_kindled_deeds,
        sheet_name,
    )
    from world.magic.types.kindling import KindlingAct  # noqa: PLC0415

    healer = action_request.initiator_persona.character_sheet
    patient = action_request.target_persona.character_sheet
    award_kindled_deeds(
        healer,
        act=KindlingAct(
            kind=KindlingActKind.AID,
            target=patient,
            aids=True,
            label=act_label("Treated", sheet_name(healer, patient)),
        ),
        outcome=outcome.outcome,
    )

    content = _describe_treatment_outcome(
        action_request.initiator_persona,
        action_request.target_persona,
        treatment,
        target_effect,
        outcome,
    )
    interaction = create_interaction(
        persona=action_request.initiator_persona,
        content=content,
        mode=InteractionMode.POSE,
        scene=action_request.scene,
    )
    # ADR-0293 decision 3: system-authored rows record what happened; only a
    # player-authored row that addresses someone is governed by reachability. This
    # content is machine-rendered from a resolved SceneActionRequest, and its target
    # is the request's own already-validated `target_persona`, so the target row goes
    # through `write_target_personas` rather than `create_interaction`'s validated
    # kwarg -- the same routing combat's `create_action_interaction_core` uses for a
    # mechanical row written under a player's persona. `respond_to_action_request` has
    # no `UnreachableError` handler (only `Action.run` and `submit_pose` do), so a
    # target who merely walked out of the room between request and resolution would
    # otherwise 500 the REST resolution of an action they already consented to.
    write_target_personas(interaction, [action_request.target_persona])
    # #3807: this row was persisted and delivered to nobody live. Deliver on commit,
    # after the target row above so the involvement mark has target_persona_ids.
    deliver_outcome_interaction(
        interaction,
        location=action_request.initiator_persona.character_sheet.character.location,
    )

    action_request.status = ActionRequestStatus.RESOLVED
    action_request.resolved_at = timezone.now()
    action_request.resolved_difficulty = 0
    action_request.result_interaction = interaction.stored
    action_request.save(
        update_fields=[
            "status",
            "resolved_at",
            "resolved_difficulty",
            "result_interaction",
        ]
    )
    return None


if TYPE_CHECKING:
    from collections.abc import Sequence

    from django.core.exceptions import ValidationError
    from evennia.objects.models import ObjectDB

    from actions.models.action_templates import ActionTemplate
    from actions.types import PendingActionResolution, StepResult, WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import (
        CheckResult,
        ExtraTraitTerm,
        ModifierBreakdown,
        ModifierContribution,
    )
    from world.conditions.exceptions import TreatmentError
    from world.conditions.models import ConditionInstance, TreatmentTemplate
    from world.conditions.types import TreatmentOutcome
    from world.magic.exceptions import MagicError
    from world.magic.models import FuryTier, PendingAlteration, Resonance, Technique, Thread
    from world.magic.types import SoulfrayReveal
    from world.magic.types.power_ledger import PowerLedger
    from world.magic.types.pull import CastPullDeclaration, ResolvedPullEffect
    from world.quirks.types import CheckContext, OpenedCheckContext
    from world.scenes.boon_services import BoonAsk
    from world.scenes.persuasion import Attempt
    from world.scenes.place_models import Place
    from world.vitals.models import Wound
    from world.worship.types import InvocationChoice, InvocationRequest


def resolve_delivery(*, requested: str, template: ActionTemplate | None) -> str:
    """Resolve the audience routing for an action: override > template > POSE (#903)."""
    if requested:
        return requested
    if template is not None and template.default_delivery:
        return template.default_delivery
    return ActionDelivery.POSE


# Cache for social_engagement category - initialized on first access.
_SOCIAL_ENGAGEMENT_CATEGORY: KudosSourceCategory | None = None


def _get_social_engagement_category() -> KudosSourceCategory:
    """Lazy-load the social_engagement KudosSourceCategory from DB.

    Uses module-level caching to avoid repeated DB lookups.
    """
    global _SOCIAL_ENGAGEMENT_CATEGORY  # noqa: PLW0603
    if _SOCIAL_ENGAGEMENT_CATEGORY is None:
        _SOCIAL_ENGAGEMENT_CATEGORY = KudosSourceCategory.objects.get(name="social_engagement")
    return _SOCIAL_ENGAGEMENT_CATEGORY


def _validate_technique_enhancement(
    *,
    technique: Technique,
    action_key: str,
    character_id: int,
) -> None:
    """Validate that a technique may be used with an action request.

    Raises ValidationError if:
    - No ActionEnhancement links this technique to the given action_key.
    - The character does not know this technique.

    Args:
        technique: The technique being applied.
        action_key: The action key to check for an enhancement record.
        character_id: The ObjectDB PK of the initiating character.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from actions.models import ActionEnhancement  # noqa: PLC0415
    from world.magic.models import CharacterTechnique  # noqa: PLC0415

    if not ActionEnhancement.objects.filter(
        base_action_key=action_key,
        technique=technique,
    ).exists():
        msg = f"Technique '{technique}' has no ActionEnhancement for action '{action_key}'."
        raise ValidationError(msg)

    if not CharacterTechnique.objects.filter(
        character_id=character_id,
        technique=technique,
    ).exists():
        msg = f"Character does not know technique '{technique}'."
        raise ValidationError(msg)


def _validate_invocation_choice(
    *,
    initiator_persona: Persona,
    action_key: str,
    action_template: ActionTemplate | None,
    invoke: InvocationChoice | None,
) -> InvocationRequest | None:
    """Check a Call on favor choice on a scene action (#4333); None when absent.

    Raises ``ValidationError`` with the player-facing reason: the action has no
    check of its own to add the bonus to, or the character cannot invoke the
    being now.
    """
    if invoke is None:
        return None
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.scenes.favor_invocation import MSG_NOT_ON_THIS_ACTION  # noqa: PLC0415
    from world.worship.exceptions import FavorInvocationRefused  # noqa: PLC0415
    from world.worship.invocation_services import resolve_invocation_choice  # noqa: PLC0415

    if action_template is None or action_key in CUSTOM_ACTION_RESOLVERS:
        raise ValidationError(MSG_NOT_ON_THIS_ACTION)
    try:
        return resolve_invocation_choice(initiator_persona.character_sheet, invoke)
    except FavorInvocationRefused as exc:
        raise ValidationError(exc.user_message) from exc


def _action_template_for_key(action_key: str) -> ActionTemplate | None:
    """Resolve the ActionTemplate a registry social action resolves through.

    The consent path runs the template's check chain, so a targeted social request
    needs its ``action_template`` set at creation. Registry social singletons resolve
    their template via ``Action.resolve_action_template()`` — by ``template_name`` for
    the ordinary case, None for action_keys without one (standalone casts, rituals),
    or by another field entirely for an override like ``SettleAction`` (#4091, found by
    ``settles_allegiance``, never by name).
    """
    from actions.registry import get_action  # noqa: PLC0415

    action_obj = get_action(action_key)
    if action_obj is None:
        return None
    return action_obj.resolve_action_template()


def _dispatch_action_effects(
    action_request: SceneActionRequest,
    actor: ObjectDB,
    target: ObjectDB,
) -> None:
    """Fire the request's registry action's inherent target effects (#1172).

    The consent path resolves the template's check chain via ``start_action_resolution``
    but never reaches the ``Action``'s ``execute()``; social actions with built-in
    effects (RestoreSense's ``RemoveConditionOnCheckConfig``) dispatch them here so
    the effect fires on the live player path. No-op for actions without inherent
    effects and for non-registry action_keys (standalone casts, rituals).
    """
    from actions.registry import get_action  # noqa: PLC0415

    action_obj = get_action(action_request.action_key)
    if action_obj is None:
        return
    action_obj.dispatch_effects(actor, target)


def _validate_request_preconditions(  # noqa: PLR0913 - mirrors create_action_request
    *,
    initiator_persona: Persona,
    target_persona: Persona | None,
    action_key: str,
    action_template: ActionTemplate | None,
    technique: Technique | None,
    delivery: str,
    boon: BoonAsk | None,
    additional_target_personas: list[Persona] | None = None,
    scene: Scene | None = None,
) -> None:
    """Every refusal that must land BEFORE any row exists.

    An ineligible ask (uncoverable amount, item not held, vault stub) must not
    leave an orphan request behind (#2540), so the boon checks run here rather
    than after the create.

    The two boon guards mirror each other: a boon payload riding a non-boon
    action key would attach silently, ride that action's own consent category,
    phantom-shift NPC difficulty via ``npc_boon_tier_shift``, and strand an
    unfulfillable Boon row (only the boon resolver fires ``fulfill_boon``); a
    boon action key with no payload has nothing to ask for. Both are rejected
    at this one dispatch orchestrator, so every entry path (API, telnet) is
    covered rather than just the ones that remember to pass ``boon=``.

    ``check_boon_availability`` is the #2540 slice 3 honest-unavailability
    short-circuit: a well-formed MATERIAL ask against an empty bucket raises
    ``BoonUnavailable`` for NPC and piloted targets alike, so it never reaches a
    piloted target's consent queue — no roll, no consent burn, no affection drain.

    Only the EXPLICIT delivery override is validated here. The template default
    is resolved at resolution time (the template FK is attached later in the
    pipeline), where a placeless TABLE_TALK default falls back to POSE.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.species.appetites import (  # noqa: PLC0415
        FEEDING_ACTION_KEYS,
        NO_APPETITE,
        has_appetite,
    )

    if technique is not None:
        _validate_technique_enhancement(
            technique=technique,
            action_key=action_key,
            character_id=initiator_persona.character_sheet_id,
        )

    targets = [target_persona, *(additional_target_personas or [])]
    _refuse_untagged_action_on_pc(
        initiator_persona=initiator_persona,
        targets=targets,
        action_template=action_template,
    )
    _refuse_closed_social_targets(
        initiator_persona=initiator_persona,
        targets=targets,
        action_template=action_template,
        scene=scene,
    )

    if action_template is None or action_template.category != ActionCategory.SOCIAL:
        # A social action was asked above, through its consent path. Treatment and the anima
        # ritual have none, so a block or mute is asked here (#5846).
        _refuse_closed_requests(initiator_persona=initiator_persona, targets=targets, scene=scene)

    if action_template is not None and action_template.settles_allegiance:
        from world.npc_services.allegiance import allegiance_instance_on  # noqa: PLC0415

        target_character = target_persona.character_sheet.character if target_persona else None
        if target_character is None or allegiance_instance_on(target_character) is None:
            msg = "They are under no charm to settle."
            raise ValidationError(msg)

    if action_key in FEEDING_ACTION_KEYS and not has_appetite(initiator_persona.character_sheet):
        raise ValidationError(NO_APPETITE)

    _validate_request_boon(boon, action_key, initiator_persona, target_persona)

    if delivery == ActionDelivery.TABLE_TALK and current_place_for(initiator_persona) is None:
        msg = "Table-talk delivery requires you to be at a place."
        raise ValidationError(msg)


def _validate_request_boon(
    boon: BoonAsk | None,
    action_key: str,
    initiator_persona: Persona,
    target_persona: Persona | None,
) -> None:
    """Check the boon payload and whether the target can supply it."""
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    if boon is not None:
        from world.scenes.boon_services import (  # noqa: PLC0415
            check_boon_availability,
            validate_boon_ask,
        )

        if action_key not in BOON_ACTION_KEYS:
            msg = "That request cannot carry a boon. Use a boon request instead."
            raise ValidationError(msg)
        validate_boon_ask(
            ask=boon,
            target_persona=target_persona,
            asker_sheet=initiator_persona.character_sheet,
        )
        check_boon_availability(ask=boon, target_persona=target_persona)
    elif action_key in BOON_ACTION_KEYS:
        msg = "This ask needs a boon payload."
        raise ValidationError(msg)


def is_contested_social_template(template: ActionTemplate | None) -> bool:
    """True for a single-target social template, the kind a PC resists from an NPC (#4418).

    The flipped roll and the refusal of an untagged action on a player character
    (``_refuse_untagged_action_on_pc``) apply only to these. The same scope as the
    ``npc-resist-checks`` Required-content sentinel (social, single target).
    """
    return (
        template is not None
        and template.category == ActionCategory.SOCIAL
        and template.target_type == ActionTargetType.SINGLE
    )


# The sentences a sender reads when a contested social template has no consent group (#5412).
UNTAGGED_ACTION_ON_PC_REFUSAL = "That action can't be used on a player character yet."
UNTAGGED_NPC_ACTION_ON_PC_REFUSAL = "That action can't be used by an NPC on a player character yet."


def _refuse_untagged_action_on_pc(
    *,
    initiator_persona: Persona,
    targets: list[Persona | None],
    action_template: ActionTemplate | None,
) -> None:
    """Refuse a contested social action on any PC when the template lacks its tags (#4418, #5412).

    Only a contested social template aimed at a player character can be refused. Every PC
    target is checked, the primary and each additional target alike.

    A template with no consent category is refused whoever acts: the category is what puts a
    target's consent settings in front of the action, so an untagged action would skip them.
    Seduce was that action until #5412 gave it the Romantic group.

    An NPC acting also needs ``resist_check_type``: a PC resists an NPC's action with that
    check, and the consent category decides whether they may refuse it. A template missing
    either fails closed rather than becoming a resist-only request.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    if not is_contested_social_template(action_template):
        return
    if not any(target is not None and _target_answers_for_itself(target) for target in targets):
        return
    if _persona_is_npc(initiator_persona):
        if (
            action_template.resist_check_type_id is not None
            and action_template.consent_category_id is not None
        ):
            return
    elif action_template.consent_category_id is not None:
        return
    raise ValidationError(untagged_action_refusal(initiator_persona))


def untagged_action_refusal(initiator_persona: Persona) -> str:
    """The sentence refusing a contested social template that has no consent group (#5412).

    The request path and the action's prerequisite both give this sentence, so a player reads
    the same words however the action was sent. It names the NPC case when an NPC sends it.
    """
    if _persona_is_npc(initiator_persona):
        return UNTAGGED_NPC_ACTION_ON_PC_REFUSAL
    return UNTAGGED_ACTION_ON_PC_REFUSAL


# The one sentence a sender reads when a social action is closed to them (#5412). Every cause
# reads the same: a consent group's mode, a blacklist row, the master switch, a block and an IC
# mute. The name is the persona as the sender addressed it, never a real name behind a disguise.
NOT_RECEPTIVE_REFUSAL = "{target} is not receptive."


def not_receptive_refusal(target_persona: Persona) -> str:
    """The refusal sentence for a closed social action aimed at *target_persona* (#5412)."""
    return NOT_RECEPTIVE_REFUSAL.format(target=target_persona.name)


def social_action_closed_to_sender(
    *,
    initiator_persona: Persona,
    target_persona: Persona,
    action_template: ActionTemplate | None,
) -> bool:
    """True when the target's settings close this social action to this sender (#5412).

    The one decision behind the request refusal, the action's prerequisite and the persona
    menu. See :func:`social_actions_closed_to_sender` for the order of the tests.
    """
    if action_template is None:
        return False
    return action_template.pk in social_actions_closed_to_sender(
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        action_templates=[action_template],
    )


def social_actions_closed_to_sender(
    *,
    initiator_persona: Persona,
    target_persona: Persona,
    action_templates: Iterable[ActionTemplate],
) -> set[int]:
    """The ids of the given social templates that *target_persona*'s settings close (#5412).

    The facts about the pair (a block or mute, a hidden identity, the two tenures) are read
    once, and the consent decision once per consent group, however many templates share the
    group. In order:

    - a template that is not a social template is never closed;
    - a target that does not answer for itself has no settings, so nothing is closed. A
      player character answers for itself, and so does a Story NPC a staff account holds
      (``_target_answers_for_itself``, #5439);
    - a contested social template with no consent group is closed, the same case
      ``_refuse_untagged_action_on_pc`` refuses on a request. This holds even for a player
      character with no current tenure, who has no settings to read;
    - a block or an IC mute between the two closes the template, whoever sends it;
    - a Story NPC sender is not refused by consent settings in a group that players cannot
      refuse from NPCs: the player character resists such an action and may not decline it
      (ADR-4418);
    - otherwise the target's consent settings decide. The lists are read for the face the
      sender wears (#5403): a whitelist or friendship admits that face alone, and a blacklist
      refuses the player behind any face. When the TARGET's identity is hidden from the
      sender, the sender is read as a stranger: the decision is made with no actor, so the
      lists are ignored and a group open to everyone admits.

    Every test of the pair reads the faces the two characters are WEARING
    (``active_persona_for_sheet``), never the personas the caller passes. A client names the
    target persona by id and can name any face of a character, worn or not. Reading the named
    face would let a whitelisted sender name a masked character's own face and learn from the
    answer who wears the mask, and would let a blacklisted sender slip the list by naming a
    mask the target is not wearing. So the answer is the same whichever of a character's
    personas is passed. ``target_persona`` still names the character whose settings are read.

    An identity is hidden by the one reveal rule, ``identity_revealed_to_viewer``: a mask the
    sender has not seen through, and a named alter ego, whose tie to its owner stays hidden.
    A list that admitted the sender against such a face would tell the sender who is under it.

    A character with no face at all (the primary persona is missing) closes every template.
    """
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415
    from world.roster.services.activity import is_story_npc  # noqa: PLC0415
    from world.scenes.block_services import social_control_excluded_target_ids  # noqa: PLC0415

    social = [t for t in action_templates if t.category == ActionCategory.SOCIAL]
    if not social or not _target_answers_for_itself(target_persona):
        return set()
    templates_by_group: dict[int | None, list[ActionTemplate]] = {}
    closed: set[int] = set()
    for template in social:
        if template.consent_category_id is None and is_contested_social_template(template):
            # No group puts no setting in front of the action, so the request path refuses it
            # against a player character (``_refuse_untagged_action_on_pc``); the menu must not
            # offer it either. This is read before the tenure, so the three paths agree.
            closed.add(template.pk)
            continue
        templates_by_group.setdefault(template.consent_category_id, []).append(template)
    owner_tenure = player_tenure_behind(target_persona)
    if owner_tenure is None:
        return closed
    worn = _worn_faces(initiator_persona, target_persona)
    if worn is None:
        return {template.pk for template in social}
    worn_initiator, worn_target = worn

    blocked = bool(
        social_control_excluded_target_ids(
            initiator_persona=worn_initiator, target_personas=[worn_target]
        )
    )
    actor_tenure = (
        None
        if _target_hidden_from(worn_initiator, worn_target)
        else player_tenure_behind(worn_initiator)
    )
    sender_is_story_npc = is_story_npc(initiator_persona.character_sheet)
    for group_templates in templates_by_group.values():
        category = group_templates[0].consent_category
        skips_consent = (
            category is not None and sender_is_story_npc and not category.is_refusable_from_npcs()
        )
        if blocked or (
            not skips_consent
            and consent_blocks_targeting(
                owner_tenure=owner_tenure,
                category=category,
                actor_tenure=actor_tenure,
                actor_persona=worn_initiator,
            )
        ):
            closed.update(template.pk for template in group_templates)
    return closed


def _worn_faces(
    initiator_persona: Persona, target_persona: Persona
) -> tuple[Persona, Persona] | None:
    """The faces the two characters are wearing now, the sender's first (#5412).

    None when either character has no face to wear: ``active_persona_for_sheet`` raises
    ``Persona.DoesNotExist`` only when a sheet has lost its primary persona, and the caller
    turns that into a refusal.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        return (
            active_persona_for_sheet(initiator_persona.character_sheet),
            active_persona_for_sheet(target_persona.character_sheet),
        )
    except Persona.DoesNotExist:
        return None


def _target_hidden_from(worn_initiator: Persona, worn_target: Persona) -> bool:
    """True when the sender may not know who is under the face the target wears (#5412).

    Read through the one reveal rule, ``identity_revealed_to_viewer``. A primary face is
    revealed. A mask (``Persona.is_fake_name``) is revealed only to a character who has seen
    through it. A named alter ego is never revealed, because its tie to its owner stays
    hidden. A character's own face is always revealed to itself.
    """
    from world.scenes.persona_display import identity_revealed_to_viewer  # noqa: PLC0415

    return not identity_revealed_to_viewer(worn_target, viewer_sheet=worn_initiator.character_sheet)


def _refuse_closed_social_targets(
    *,
    initiator_persona: Persona,
    targets: list[Persona | None],
    action_template: ActionTemplate | None,
    scene: Scene | None,
) -> None:
    """Refuse the request when any target's settings close the action to the sender (#5412).

    Every target is read, the primary and each additional one, and the request is refused
    whole, naming the first closed target. Nothing is written for a refused request except
    the staff flag for a blocked pair, which is written before the refusal is raised.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.scenes.block_services import flag_blocked_contact_attempt  # noqa: PLC0415

    for target in targets:
        if target is None:
            continue
        if social_action_closed_to_sender(
            initiator_persona=initiator_persona,
            target_persona=target,
            action_template=action_template,
        ):
            flag_blocked_contact_attempt(
                initiator_persona=initiator_persona, target_persona=target, scene=scene
            )
            raise ValidationError(not_receptive_refusal(target))


def _refuse_closed_requests(
    *, initiator_persona: Persona, targets: list[Persona | None], scene: Scene | None
) -> None:
    """Refuse a request with no social consent path across a block or mute (#5846).

    A target that does not answer for itself takes what is done to it, as with a social
    action.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.scenes.block_services import closed_request_targets  # noqa: PLC0415

    asked = [
        target for target in targets if target is not None and _target_answers_for_itself(target)
    ]
    closed = closed_request_targets(
        sender_sheet=initiator_persona.character_sheet,
        target_sheets=[target.character_sheet for target in asked],
        flag=True,
        scene=scene,
    )
    if closed:
        target = next(t for t in asked if t.character_sheet == closed[0])
        raise ValidationError(not_receptive_refusal(target))


def _validated_aim_and_source(
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    aim: str,
    source_interaction: Interaction | None,
) -> tuple[str, Interaction | None]:
    """The aim and the interaction a new request is stored with (#5381), or ``ValidationError``.

    Checked here for every caller, not only the REST serializer: telnet and direct
    service calls reach ``create_action_request`` without one.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.scenes.pending_actions import (  # noqa: PLC0415
        MSG_AIM_NEEDS_TARGET,
        clean_aim,
        source_interaction_for,
    )

    aim = clean_aim(aim)
    if aim and target_persona is None:
        raise ValidationError(MSG_AIM_NEEDS_TARGET)
    return aim, source_interaction_for(
        scene=scene, initiator_persona=initiator_persona, interaction=source_interaction
    )


@transaction.atomic
def _continue_persuasion(  # noqa: PLR0913 - the one request a contest continues through
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona,
    aim: str,
    delivery: str,
    delivery_receivers: Iterable[Persona] | None,
    technique: Technique | None,
    effort_level: str,
    paid_or_attached: tuple[object, ...],
) -> SceneActionRequest | None:
    """Reopen the request an ongoing persuasion contest began with, or ``None`` for a new one.

    The contest rows are locked, so this alone runs in a transaction. A refused request
    (``create_action_request`` raises before reaching here) keeps the staff flag it wrote.
    """
    from world.scenes.persuasion import prepare, resume  # noqa: PLC0415

    request = resume(
        scene, initiator_persona, target_persona, aim, delivery, delivery_receivers, technique
    )
    if request is not None and not _target_answers_for_itself(target_persona):
        prepare(
            initiator_persona.character_sheet,
            target_persona.character_sheet,
            scene=scene,
            request=request,
        )
    # Paid declarations have their own immutable audit rows. A fresh attempt with
    # one of those keeps the contest and its opening request, never the old bonus.
    if (
        request is None
        or any((*paid_or_attached, request.invoke_being_id, request.fury_commitment_id))
        or SceneActionPullDeclaration.objects.filter(request=request).exists()
    ):
        return None
    request.status = ActionRequestStatus.PENDING
    request.resolved_at = None
    request.result_interaction = None
    request.effort_level = effort_level
    request.save(update_fields=["effort_level", "status", "resolved_at", "result_interaction"])
    request._auto_resolve_result = _auto_resolve_npc_targets(request)  # noqa: SLF001
    return request


def create_action_request(  # noqa: PLR0913 - the one dispatch orchestrator
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    action_key: str,
    effort_level: str = "medium",
    technique: Technique | None = None,
    ritual_id: int | None = None,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    delivery: str = "",
    delivery_receivers: list[Persona] | None = None,
    additional_target_personas: list[Persona] | None = None,
    pull: CastPullDeclaration | None = None,
    treatment: TreatmentTemplate | None = None,
    target_condition_instance: ConditionInstance | None = None,
    target_pending_alteration: PendingAlteration | None = None,
    target_wound: Wound | None = None,
    thread_used: Thread | None = None,
    boon: BoonAsk | None = None,
    invoke: InvocationChoice | None = None,
    check_context: CheckContext | None = None,
    aim: str = "",
    source_interaction: Interaction | None = None,
) -> SceneActionRequest:
    """Create a pending action request for consent.

    The request starts in PENDING status. The target must accept or deny
    before resolution can proceed.

    When ritual_id is provided (a Ritual.id with execution_kind=SCENE_ACTION),
    the snapshot fields are populated from the ritual's check specification so
    the accepted request carries a full audit trail of the ritual config at
    fire time.

    Args:
        scene: The scene where this action takes place.
        initiator_persona: The persona attempting the action.
        target_persona: The persona being targeted.
        action_key: Key identifying the action type.
        effort_level: EffortLevel value declared by the initiator at dispatch.
            Modifies the check and scales social fatigue. Defaults to "medium".
            Difficulty is left at NORMAL (model default); the defender sets it later.
        technique: Optional technique to enhance this action. Must have an
            ActionEnhancement record for the given action_key and the
            initiator's character must know it.
        ritual_id: Optional Ritual PK (execution_kind=SCENE_ACTION). When provided,
            snapshot fields (stat, skill, specialization, resonance, check_type,
            target_difficulty) are populated from the ritual's sidecar config.
        fury_commitment: Optional FuryTier the initiator declares for this action.
        fury_resonance: the kindled Resonance she gives in to; its strength caps the tier.
        delivery: Explicit audience-routing override (#903). Blank defers to
            the template's default_delivery at resolution time.
        delivery_receivers: Explicit WHISPER audience. Empty/None = the
            action target alone.
        additional_target_personas: Optional additional targets beyond the
            primary (``target_persona``). Each persona gets a ``SceneActionTarget``
            row. NPC additional targets are auto-resolved immediately (#572);
            PC additional targets stay PENDING until they respond.
        pull: Optional declared thread pull (#1919). Persisted as a
            ``SceneActionPullDeclaration`` on the request so it survives the
            consent gap. Charged exactly once at accept-time via
            ``_charge_social_pull``. ``None`` for actions without a pull.
        treatment: Optional TreatmentTemplate being attempted (treat_condition only).
            Set at creation — not after, via a post-hoc save — so it's already on the
            row before auto-resolve may fire for an NPC target (#2214).
        target_condition_instance: Optional ConditionInstance being treated.
        target_wound: Optional Wound a mending treatment names (#5436).
        target_pending_alteration: Optional PendingAlteration being treated.
        thread_used: Optional bond Thread paying a treatment's cost.
        boon: Optional structured-ask payload (#2540, boon action only). Validated
            up front (ask-time eligibility, dial 1) and persisted as the request's
            ``Boon`` row BEFORE NPC auto-resolve fires, so the payload exists for
            the pending-consent UI and the NPC-side cost band alike.
        invoke: Optional Call on favor choice (#4333). Checked now (favor above
            zero, a use left this week) and persisted on the request; the
            invocation rolls when the action's check does, and its bonus joins
            that check's contributions. Refused for an action with no check of
            its own (a standalone cast, a custom-resolved action).
        check_context: Optional goal, like or struggle the initiator says the action's
            roll is about, and a reverie to spend on it (#5381). The caller has checked
            the entries; it is kept with the request (``StoredCheckContext``) BEFORE NPC
            auto-resolve, and nothing is drawn or taken until the roll happens.
        aim: Optional short line saying what the action is for (#5381), the tail of
            "<Actor> is trying to <act> ...": "into leaving with her". One line of at
            most ``ACTION_AIM_MAX_LENGTH`` characters; only an action on someone takes
            one. The target reads it on the consent prompt, and the readers of
            ``source_interaction`` read it in the line.
        source_interaction: The pose, say, whisper or table talk this action was sent
            with (#5381): the initiator's own writing in this scene. While the target
            has not answered, that interaction's readers read that the initiator is
            trying the action (``world.scenes.pending_actions``). None, or an unstored
            row from an ephemeral scene, links nothing and shows nothing.

    Returns:
        The created SceneActionRequest. Status is PENDING when the primary
        target is a PC, or when the primary target is an NPC but the request
        isn't yet resolvable (see ``_request_is_resolvable`` — e.g. no
        ``action_template`` attached). Status is RESOLVED when the primary
        (and/or additional) NPC target(s) auto-resolve at creation time
        (#2214, #572). When auto-resolution fires, its result is NOT carried
        by this return value — it's stashed on the transient
        ``request._auto_resolve_result`` attribute for callers that need it
        (e.g. the REST view surfaces it in the create response's ``result``
        key).

    Raises:
        ValidationError: If technique is provided but fails validation, if
            TABLE_TALK delivery is requested while the initiator is not at a
            place, if a boon ask is ineligible (see ``validate_boon_ask``), if the
            aim is too long, on two lines or on an action with no target, or if
            ``source_interaction`` is not the initiator's own writing in this scene.
        BoonUnavailable: If a well-formed MATERIAL boon ask names a category the
            target's bucket holds none of (#2540 slice 3 honest unavailability —
            NOT a validation error; no row is created either way).
    """
    aim, source_interaction = _validated_aim_and_source(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        aim=aim,
        source_interaction=source_interaction,
    )

    # Resolved once and reused below (SceneActionRequest.action_template) rather than
    # calling _action_template_for_key(action_key) a second time.
    action_template = _action_template_for_key(action_key)
    _validate_request_preconditions(
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        action_key=action_key,
        action_template=action_template,
        technique=technique,
        delivery=delivery,
        boon=boon,
        additional_target_personas=additional_target_personas,
        scene=scene,
    )

    snapshot_kwargs: dict[str, object] = {}
    if ritual_id is not None:
        snapshot_kwargs = _snapshot_kwargs_from_ritual(ritual_id)
    invocation = _validate_invocation_choice(
        initiator_persona=initiator_persona,
        action_key=action_key,
        action_template=action_template,
        invoke=invoke,
    )

    if action_key == meter_keys.PERSUADE and target_persona is not None:
        continued = _continue_persuasion(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            aim=aim,
            delivery=delivery,
            delivery_receivers=delivery_receivers,
            technique=technique,
            effort_level=effort_level,
            paid_or_attached=(
                pull,
                invocation,
                check_context,
                fury_commitment,
                source_interaction,
            ),
        )
        if continued is not None:
            tell_waiting_target(continued)
            return continued

    request = SceneActionRequest.objects.create(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        action_key=action_key,
        action_template=action_template,
        effort_level=effort_level,
        status=ActionRequestStatus.PENDING,
        technique=technique,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        delivery=delivery,
        treatment=treatment,
        target_condition_instance=target_condition_instance,
        target_pending_alteration=target_pending_alteration,
        target_wound=target_wound,
        thread_used=thread_used,
        invoke_being=invocation.being if invocation is not None else None,
        invoke_line=invocation.player_line if invocation is not None else "",
        aim=aim,
        source_interaction=source_interaction,
        **snapshot_kwargs,
    )
    if delivery_receivers:
        request.delivery_receivers.set(delivery_receivers)
    additional = additional_target_personas or []
    for persona in additional:
        SceneActionTarget.objects.create(action_request=request, target_persona=persona)
    _attach_request_payloads(request, pull, boon, check_context)
    # #2214: always attempt auto-resolve — a lone NPC primary target (no additional
    # rows) must resolve too, not just the multi-target case. The result is stashed as
    # a transient attribute (mirrors interaction_services.py's _active_scene_cache
    # idiom) rather than changed into create_action_request's return type, which 30+
    # existing callers across the test suite expect to stay a bare SceneActionRequest.
    request._auto_resolve_result = _auto_resolve_npc_targets(request)  # noqa: SLF001

    # #1278 — if the initiator is a blocked player reaching the blocker (via any identity), flag
    # the attempt for staff. The coded block stops the exact pair; circumvention is not code-
    # prevented (that would leak the alt), so staff review it instead.
    from world.scenes.block_services import flag_blocked_contact_attempt  # noqa: PLC0415

    for persona in [target_persona, *additional]:
        if persona is not None:
            flag_blocked_contact_attempt(
                initiator_persona=initiator_persona, target_persona=persona, scene=scene
            )
    # #5381: while the target has not answered, the interaction this request came with says
    # that the initiator is trying the action, so its readers read it again.
    if request.status == ActionRequestStatus.PENDING:
        from world.scenes.pending_actions import notify_request_interaction_changed  # noqa: PLC0415

        notify_request_interaction_changed(request)
        tell_waiting_target(request)
    return request


def _attach_request_payloads(
    request: SceneActionRequest,
    pull: CastPullDeclaration | None,
    boon: BoonAsk | None,
    check_context: CheckContext | None,
) -> None:
    # #1919: Persist the pull declaration BEFORE auto-resolving NPC targets so
    # the declaration exists when _charge_social_pull fires during auto-resolve.
    if pull is not None:
        decl = SceneActionPullDeclaration.objects.create(
            request=request,
            tier=pull.tier,
        )
        ScenePullThread.objects.bulk_create(
            ScenePullThread(
                declaration=decl, thread=thread, paying_resonance_id=pull.payer_for(thread).pk
            )
            for thread in pull.threads
        )
    # #2540: persist the boon payload BEFORE auto-resolving NPC targets so the ask
    # exists when the NPC-side cost band and the boon resolver fire during auto-resolve.
    if boon is not None:
        from world.scenes.boon_services import create_boon_for_request  # noqa: PLC0415

        create_boon_for_request(request, boon)
    # #5381: keep the check context with the request BEFORE auto-resolving NPC targets,
    # so the roll an NPC target answers at once finds it.
    if check_context is not None:
        from world.quirks.check_context import store_check_context  # noqa: PLC0415

        store_check_context(check_context, scene_action_request=request)


def _snapshot_kwargs_from_ritual(ritual_id: int) -> dict[str, object]:
    """Build snapshot field kwargs from a Ritual + RitualCheckConfig row.

    Args:
        ritual_id: PK of the Ritual (execution_kind=SCENE_ACTION) to snapshot.

    Returns:
        Dict of snapshot_* kwargs ready to spread into SceneActionRequest.objects.create().

    Raises:
        Ritual.DoesNotExist: If no matching row is found.
    """
    from world.magic.models.rituals import Ritual  # noqa: PLC0415

    ritual = Ritual.objects.select_related(
        "check_config__stat",
        "check_config__skill",
        "check_config__specialization",
        "check_config__primal_resonance",
        "check_config__outward_resonance",
        "check_config__check_type",
    ).get(id=ritual_id)

    config = ritual.check_config

    return {
        "snapshot_ritual": ritual,
        "snapshot_stat": config.stat,
        "snapshot_skill": config.skill,
        "snapshot_specialization": config.specialization,
        "snapshot_primal_resonance": config.primal_resonance,
        "snapshot_resonance": config.outward_resonance,
        "snapshot_check_type": config.check_type,
        "snapshot_target_difficulty": difficulty_points(config.target_difficulty_level),
    }


def _compute_difficulty_override_for_primary(
    action_request: SceneActionRequest,
    resist_effort: str,
) -> int | None:
    """Compute the difficulty override for the primary target, applying resist fatigue if needed.

    Returns None when there is no primary target (area/standalone-cast requests).
    """
    if action_request.target_persona is None:
        return None
    if _pc_resists(action_request, action_request.target_persona):
        return _resisted_difficulty(
            action_request, action_request.target_persona.character_sheet, resist_effort
        )
    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.checks.services import compute_resist_increment  # noqa: PLC0415
    from world.fatigue.services import apply_fatigue  # noqa: PLC0415
    from world.scenes.boon_services import npc_boon_tier_shift  # noqa: PLC0415
    from world.scenes.social_difficulty import (  # noqa: PLC0415
        points_against_target,
        resolved_difficulty_word,
    )

    word = resolved_difficulty_word(
        action_request=action_request,
        difficulty_choice=action_request.difficulty_choice,
        target_sheet=action_request.target_persona.character_sheet,
        # #2540 dial 2: the mandatory NPC-side relative-cost band for boon asks —
        # 0 for every other request and for piloted targets (their choice rules).
        extra_tier_modifier=npc_boon_tier_shift(action_request),
    )
    if resist_effort:
        increment = compute_resist_increment(
            action_request.target_persona.character_sheet.character,
            resist_effort,
            # #3066: the defender declared this effort (fatigue is about to be
            # charged for it below) — award them Composure dev points for it too.
            award_development=True,
        )
        apply_fatigue(
            action_request.target_persona.character_sheet,
            ActionCategory.SOCIAL,
            RESIST_FATIGUE_BASE,
            resist_effort,
        )
    else:
        increment = _npc_passive_resist_increment(action_request.target_persona)
    base, increment = points_against_target(
        action_request,
        word,
        action_request.target_persona.character_sheet.character,
        increment,
    )
    return _graded_scene_difficulty(
        action_request=action_request,
        target_persona=action_request.target_persona,
        base=base,
        increment=increment,
    )


def _pc_resists(action_request: SceneActionRequest, target_persona: Persona) -> bool:
    """True when ``target_persona`` (a PC) rolls to resist an NPC's action (#4418).

    The NPC never rolls: the PC rolls the template's ``resist_check_type`` instead.
    """
    template = action_request.action_template
    return (
        is_contested_social_template(template)
        and template.resist_check_type_id is not None
        and npc_acts_on_pc(action_request, target_persona)
    )


def _resisted_difficulty(
    action_request: SceneActionRequest,
    resister_sheet: CharacterSheet,
    resist_effort: str,
) -> int:
    """The difficulty a resisting PC rolls against: the NPC's rating in the action (#4418).

    The NPC's pre-roll rating in the template's ``check_type``, shifted by the template's
    ``difficulty_tier_modifier`` bands. The PC's resist effort is their roll's effort (no
    resist increment here); it still costs them social fatigue.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.checks.services import compute_check_rating  # noqa: PLC0415
    from world.fatigue.services import apply_fatigue  # noqa: PLC0415

    template = action_request.action_template
    initiator_character = action_request.initiator_persona.character_sheet.character
    if resist_effort:
        apply_fatigue(resister_sheet, ActionCategory.SOCIAL, RESIST_FATIGUE_BASE, resist_effort)
    return (
        compute_check_rating(initiator_character, template.check_type)
        + DIFFICULTY_BAND_STEP * template.difficulty_tier_modifier
    )


def _graded_scene_difficulty(
    *,
    action_request: SceneActionRequest,
    target_persona: Persona,
    base: int,
    increment: int,
) -> int:
    """Final scene difficulty for one target, through the shared social function (#4145).

    The defender's resist ``increment`` is computed by the caller (it carries the PC's
    development award and fatigue, or the NPC's passive medium effort) and passed in so the
    shared function does not recompute it. ``perceiver_sheet`` is deliberately not passed:
    scenes add the relationship-gated contributions at check-modifier time already.

    The action is subtle (#5381, the target's ``subtle_tier`` card term) when its template
    defaults to a whisper, however the player delivers it this time.
    """
    from world.checks.social_target import social_target_difficulty  # noqa: PLC0415

    template = action_request.action_template
    difficulty = social_target_difficulty(
        actor_sheet=action_request.initiator_persona.character_sheet,
        target_character=target_persona.character_sheet.character,
        check_type=template.check_type if template is not None else None,
        base_difficulty=base,
        resist_increment=increment,
        subtle=template is not None and template.default_delivery == ActionDelivery.WHISPER,
    ).difficulty
    # An easy word at a low level is below 0 points; a technique-carried action keeps its floor.
    return max(0, difficulty) if action_request.technique is not None else difficulty


def _npc_passive_resist_increment(persona: Persona) -> int:
    """An NPC target's passive Composure resistance, medium effort (#4145).

    PCs choose a resist effort and pay fatigue for it; an NPC has no one to choose, so it
    resists at a fixed medium effort with no fatigue and no development award.

    This asks ``_persona_is_npc``, not ``_target_answers_for_itself``: a story NPC a staff
    account holds keeps its NPC resist rating (#5439). Its player may pick an effort, and
    when they pick none it resists as any NPC does. Returning 0 for it would leave
    ``points_against_target`` subtracting its level's strength with nothing added, so it
    would be easier to sway than the same NPC held by a GM.
    """
    if not _persona_is_npc(persona):
        return 0
    from world.checks.services import compute_resist_increment  # noqa: PLC0415

    return compute_resist_increment(persona.character_sheet.character, EffortLevel.MEDIUM)


def _blacklist_initiator_for_denier(
    action_request: SceneActionRequest, denier_persona: Persona | None
) -> None:
    """Best-effort: add the request's initiator to *denier_persona*'s antagonism blacklist.

    Invoked on the DENY-and-blacklist path (#1698) so a defender can, in one motion,
    both refuse the action AND bar that actor from the action's category in future. No-op
    when the action has no consent category, or when either tenure can't be resolved (the
    blacklist is tenure-scoped). The blocked party is never told. The row names the face the
    initiator acted under, and refuses the player behind it too (#5403).
    """
    template = action_request.action_template
    category = template.consent_category if template is not None else None
    if category is None:
        return
    face = action_request.initiator_persona
    owner_tenure = player_tenure_behind(denier_persona)
    blocked_tenure = player_tenure_behind(face)
    if owner_tenure is None or blocked_tenure is None:
        return
    from world.consent.services import add_social_consent_blacklist  # noqa: PLC0415

    add_social_consent_blacklist(owner_tenure, blocked_tenure, category, face=face)


def _deny_action_request(action_request: SceneActionRequest, blacklist_actor: bool) -> None:
    """Mark an action request as denied and clean up its pull declaration.

    #1919: The pull declaration is removed so it doesn't linger as an orphan
    row (the charge never fires on DENY). Optionally blacklists the initiator
    for the denier's antagonism category (#1698).
    """
    action_request.status = ActionRequestStatus.DENIED
    action_request.resolved_at = timezone.now()
    action_request.save(update_fields=["status", "resolved_at"])
    SceneActionPullDeclaration.objects.filter(request=action_request).delete()
    if blacklist_actor:
        _blacklist_initiator_for_denier(action_request, action_request.target_persona)


def _cast_follows_pull(action_request: SceneActionRequest, target_persona: Persona | None) -> bool:
    """Whether resolving against ``target_persona`` casts a technique the pull rides (#3771)."""
    if action_request.technique is None:
        return False
    return target_persona is None or not _pc_resists(action_request, target_persona)


def _charge_primary_pull_flat_bonus(
    action_request: SceneActionRequest,
) -> tuple[int, str | None, SocialPullRolls]:
    """Charge the primary target's social pull.

    Returns (flat_bonus, fizzle_note, rolls), the last being what the pull rolled as it was
    paid (#3771).

    #1919: Charges a persisted social pull declaration exactly once before
    per-target resolution. The resolved FLAT_BONUS is threaded into
    _resolve_action_against_persona as pull_flat_bonus. On failure (balance
    drained, anchor no longer in action, lock acquired, …), the pull fizzles —
    the action resolves pull-less with a fizzle note.
    """
    pull_flat_bonus = 0
    fizzle_note: str | None = None
    rolls = SocialPullRolls()
    action_template = action_request.action_template
    if action_template is not None and action_template.check_type_id is not None:
        from world.magic.exceptions import PULL_REFUSALS, pull_fizzle_note  # noqa: PLC0415

        try:
            pull_flat_bonus = _charge_social_pull(
                action_request=action_request,
                check_type=action_template.check_type,
                rolls=rolls,
                cast_follows=_cast_follows_pull(action_request, action_request.target_persona),
            )
        except PULL_REFUSALS as exc:
            fizzle_note = pull_fizzle_note(exc)
    return pull_flat_bonus, fizzle_note, rolls


def _resolve_accepted_action_request(
    action_request: SceneActionRequest, resist_effort: str
) -> EnhancedSceneActionResult | None:
    """Resolve an accepted action request via the appropriate pipeline.

    Dispatches to a custom resolver, the standalone-cast pipeline, or the
    standard action pipeline (charging the social pull first).
    """
    custom_resolver = CUSTOM_ACTION_RESOLVERS.get(action_request.action_key)
    if custom_resolver is not None:
        return custom_resolver(action_request)
    if _is_ritual_with_own_check(action_request):
        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            resolve_ritual_request,
        )

        return resolve_ritual_request(action_request)
    if action_request.is_standalone_cast:
        from world.scenes.cast_services import resolve_accepted_cast  # noqa: PLC0415

        return resolve_accepted_cast(action_request)
    attempt = None
    if (
        action_request.action_key == meter_keys.PERSUADE
        and action_request.target_persona
        and action_request.action_template
    ):
        from world.scenes.persuasion import prepare  # noqa: PLC0415

        _refuse_closed_social_targets(
            initiator_persona=action_request.initiator_persona,
            targets=[action_request.target_persona],
            action_template=action_request.action_template,
            scene=action_request.scene,
        )
        attempt = prepare(
            action_request.initiator_persona.character_sheet,
            action_request.target_persona.character_sheet,
            scene=action_request.scene,
            request=action_request,
            resisted=_pc_resists(action_request, action_request.target_persona),
        )
    pull_flat_bonus, fizzle_note, pull_rolls = _charge_primary_pull_flat_bonus(action_request)
    difficulty_override = _compute_difficulty_override_for_primary(action_request, resist_effort)
    return _resolve_standard_action(
        action_request,
        attempt=attempt,
        difficulty_override=difficulty_override,
        pull_flat_bonus=pull_flat_bonus,
        fizzle_note=fizzle_note,
        pull_rolls=pull_rolls,
    )


def _invoke_action_resolver(
    action_request: SceneActionRequest, result: EnhancedSceneActionResult | None
) -> None:
    """Fire the registered resolver for an action request's result, if any."""
    if result is None:
        return
    resolver = get_resolver(action_request.action_key)
    if resolver is not None:
        resolver(action_request, result)


class ResistOnlyError(ValueError):
    """DENY on a request the target may resist but not refuse (#4418)."""

    user_message = "You can resist this, but not refuse it."


def request_refusal_text(
    exc: ValueError | ValidationError | MagicError | TreatmentError,
) -> str:
    """What a target reads when answering a request is refused, on the web and on telnet.

    A ``ValidationError``, a refusal of the magic or of a treatment, and a resist-only refusal
    (#4418) carry their own sentence. Any other ``ValueError`` is a request that cannot be
    resolved, and its text is for programmers.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.conditions.exceptions import TreatmentError  # noqa: PLC0415
    from world.magic.exceptions import MagicError  # noqa: PLC0415

    if isinstance(exc, ValidationError):
        return "; ".join(exc.messages)
    if isinstance(exc, (MagicError, ResistOnlyError, TreatmentError)):
        return exc.user_message
    return "That action request could not be carried out."


def npc_acts_on_pc(
    action_request: SceneActionRequest, target_persona: Persona | None = None
) -> bool:
    """True when a story NPC is the initiator and a player character the target (#4418).

    ``target_persona`` names an additional-target row's persona; it defaults to the
    request's primary target.
    """
    target = target_persona if target_persona is not None else action_request.target_persona
    if target is None or not _target_answers_for_itself(target):
        return False
    return _persona_is_npc(action_request.initiator_persona)


def request_is_resist_only(
    action_request: SceneActionRequest, target_persona: Persona | None = None
) -> bool:
    """True when a PC may resist but not refuse this request (#4418, ADR-4418).

    Only a contested social template (``is_contested_social_template``) can be: an NPC
    acting on a PC with one is resist-only unless the action's consent category, or an
    ancestor of it, is flagged ``refusable_from_npcs`` (romantic, for instance). Any
    other template from an NPC stays deniable, as it is from a PC.
    """
    if not npc_acts_on_pc(action_request, target_persona):
        return False
    template = action_request.action_template
    if not is_contested_social_template(template):
        return False
    category = template.consent_category
    if category is None:
        return True
    return not category.is_refusable_from_npcs()


def _lock_persuasion_response(action_request: SceneActionRequest) -> SceneActionRequest:
    if action_request.action_key == meter_keys.PERSUADE:
        from world.scenes.persuasion import existing  # noqa: PLC0415

        if action_request.target_persona:
            existing(
                action_request.initiator_persona.character_sheet,
                action_request.target_persona.character_sheet,
                action_request.scene,
                None,
            )
        action_request = SceneActionRequest.objects.select_for_update().get(pk=action_request.pk)
        action_request.refresh_from_db()
    return action_request


@transaction.atomic
def respond_to_action_request(
    *,
    action_request: SceneActionRequest,
    decision: str,
    difficulty: str | None = None,
    resist_effort: str = "",
    blacklist_actor: bool = False,
) -> EnhancedSceneActionResult | None:
    """Process a consent decision on an action request.

    If accepted, resolves the action via the full pipeline and creates a result
    interaction. If denied, marks the request as denied and returns None.

    Args:
        action_request: The pending action request.
        decision: ConsentDecision value (ACCEPT or DENY).
        difficulty: Optional DifficultyChoice value supplied by the defender at
            consent. When present, overrides the initiator's authored band for
            this target only (Task 4 — per-target plausibility).
        resist_effort: Optional EffortLevel value for the defender's active
            resistance. Stored on the request; increment applied in a later task.
        blacklist_actor: On DENY, also add the initiator to the denier's antagonism
            blacklist for the action's category (#1698). Ignored on ACCEPT and when the
            action has no consent category.

    Returns:
        EnhancedSceneActionResult if accepted and resolved via the cast/action
        pipeline. None if denied — or if the accepted cast resolved into combat
        instead of a check result (the #777 hostile consent-accept path).

    Raises:
        ResistOnlyError: On DENY when an NPC acts on a PC in a category the PC cannot
            refuse (#4418).
        ValueError: If the request is a non-standalone-cast with no action_template
            set (standalone cast requests resolve via the cast pipeline and do not
            require an action_template).
    """
    action_request = _lock_persuasion_response(action_request)
    if action_request.status != ActionRequestStatus.PENDING:
        return None
    # #5381: an answer takes the "is trying" line off the pose the request went with.
    from world.scenes.pending_actions import notify_request_interaction_changed  # noqa: PLC0415

    if decision == ConsentDecision.DENY:
        if request_is_resist_only(action_request):
            raise ResistOnlyError(ResistOnlyError.user_message)
        if action_request.action_key == meter_keys.PERSUADE:
            from world.scenes.action_models import PersuasionContest  # noqa: PLC0415

            for contest in PersuasionContest.objects.filter(
                scene=action_request.scene,
                actor=action_request.initiator_persona.character_sheet,
                target=action_request.target_persona.character_sheet,
                closed_at__isnull=True,
            ):
                contest.closed_at = timezone.now()
                contest.save(update_fields=["closed_at"])
        _deny_action_request(action_request, blacklist_actor)
        notify_request_interaction_changed(action_request)
        return None

    if decision == ConsentDecision.ACCEPT:
        with transaction.atomic():
            if difficulty is not None:
                action_request.difficulty_choice = difficulty
            action_request.resist_effort_level = resist_effort
            action_request.save(update_fields=["difficulty_choice", "resist_effort_level"])

            result = _resolve_accepted_action_request(action_request, resist_effort)

            if result is None or not result.progress or result.progress["closed"]:
                _accrue_engagement_for_primary(action_request)
                _invoke_action_resolver(action_request, result)
            notify_request_interaction_changed(action_request)

        return result

    return None


def _scene_is_high_stakes(action_request: SceneActionRequest) -> bool:
    """True when an active combat encounter or DANGER round is on the scene (#1919).

    Anima cost is waived (zeroed) for social pulls in low-stakes scenes — pure
    social RP with no combat encounter (status ≠ COMPLETED) and no DANGER round
    (``SceneRound.start_reason=DANGER``, non-COMPLETED). This reuses existing
    state; no new schema field.
    """
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.scenes.constants import RoundStatus, SceneRoundStartReason  # noqa: PLC0415

    scene = action_request.scene
    if scene is None:
        return False
    room = scene.room
    has_active_combat = CombatEncounter.objects.filter(
        scene=scene,
        status__in=[
            RoundStatus.DECLARING,
            RoundStatus.RESOLVING,
            RoundStatus.BETWEEN_ROUNDS,
        ],
    ).exists()
    if has_active_combat:
        return True
    if room is None:
        return False
    return scene.scene_rounds.filter(
        start_reason=SceneRoundStartReason.DANGER,
        status__in=[
            RoundStatus.DECLARING,
            RoundStatus.RESOLVING,
            RoundStatus.BETWEEN_ROUNDS,
        ],
    ).exists()


def _flat_bonus_of(resolved_effects: Sequence[ResolvedPullEffect]) -> int:
    """The summed FLAT_BONUS of a pull's effects, the inactive ones left out."""
    from world.magic.constants import EffectKind  # noqa: PLC0415

    total = 0
    for eff in resolved_effects:
        if eff.inactive:
            continue
        if eff.kind == EffectKind.FLAT_BONUS:
            total += eff.scaled_value or 0
    return total


def _charge_social_pull(
    *,
    action_request: SceneActionRequest,
    check_type: CheckType,
    rolls: SocialPullRolls | None = None,
    cast_follows: bool = False,
) -> int:
    """Charge a persisted social pull declaration and return the FLAT_BONUS total.

    Returns ``0`` when no declaration exists on the request.

    Resolves ``involved_traits`` from the check type's trait weights (plus the technique
    skill term when the request carries a technique) so TRAIT threads can be validated
    as anchor-in-action. Waives anima cost when the
    scene is not high-stakes (no active combat encounter or DANGER round).

    **Idempotent (#1919):** on first call, charges via
    ``spend_resonance_for_pull``, stamps ``charged_at`` + ``charged_flat_bonus``,
    and returns the bonus. On subsequent calls (when ``charged_at`` is already
    set — e.g. multi-target resolutions or the NPC auto-resolve path), returns
    the cached bonus without re-charging.

    A pull is deliberate, so the call that charges it also rolls the resist of a place that
    tests a paying affinity (#3771). ``rolls`` collects those and the worth the pull rolled
    for each paying affinity. The caller passes them to the cast the pull rides, which
    tells them, or settles them with ``finish_place_resists`` when there is none.
    ``cast_follows`` false marks the rolls of a pull with no cast. A pull that is refused,
    and a repeat call, roll nothing.

    Raises:
        MagicError / ProtagonismLockedError: when the pull cannot be charged
            (balance drained, anchor not in action, lock acquired, …). The caller
            (``respond_to_action_request``) catches these to degrade to a fizzle.
    """
    from world.magic.constants import SOCIAL_PULL_EXCLUDED_KINDS  # noqa: PLC0415
    from world.magic.services.magic_skills import (  # noqa: PLC0415
        involved_trait_ids,
        technique_skill_term,
    )
    from world.magic.services.resonance import spend_resonance_for_pull  # noqa: PLC0415
    from world.magic.types.pull import PullActionContext, involved_rooms  # noqa: PLC0415

    declaration = SceneActionPullDeclaration.objects.filter(request=action_request).first()
    if declaration is None:
        return 0

    # Idempotent guard: if already charged, return the cached bonus.
    if declaration.charged_at is not None:
        return declaration.charged_flat_bonus or 0

    sheet = action_request.initiator_persona.character_sheet
    threads = list(declaration.threads.filter(retired_at__isnull=True))
    if not threads:
        return 0

    target = None
    if action_request.target_persona is not None:
        target = action_request.target_persona.character_sheet.character

    # A technique-enhanced action also rolls the technique skill (#4450), so a TRAIT thread
    # on that skill is in the action: the involved traits are the template's check traits
    # plus the technique term.
    technique_terms: tuple[ExtraTraitTerm, ...] = ()
    if action_request.technique is not None:
        skill_term = technique_skill_term(sheet.character, action_request.technique)
        technique_terms = (skill_term,) if skill_term is not None else ()
    involved_traits = involved_trait_ids(check_type, technique_terms)

    # Anima waiver: waived (zeroed) when no active combat or DANGER round.
    anima_cost_override = 0 if not _scene_is_high_stakes(action_request) else None

    pull_result = spend_resonance_for_pull(
        sheet,
        declaration.tier,
        threads,
        PullActionContext(
            combat_encounter=None,
            involved_objects=involved_rooms(sheet.character.db_location_id),
            involved_traits=involved_traits,
            target=target,
            excluded_kinds=SOCIAL_PULL_EXCLUDED_KINDS,
            check_type=check_type,
        ),
        # Defense-in-depth: beseech_bonus=0 ensures no emergency draw fires
        # even if the declaration somehow carried a bonus.
        beseech_bonus=0,
        anima_cost_override=anima_cost_override,
        payers=declaration.payers(),
    )

    pull_flat_bonus = _flat_bonus_of(pull_result.resolved_effects)

    # Stamp the charge guard + cached bonus so subsequent calls (multi-target)
    # return the same bonus without re-charging.
    declaration.charged_at = timezone.now()
    declaration.charged_flat_bonus = pull_flat_bonus
    declaration.save(update_fields=["charged_at", "charged_flat_bonus"])
    from world.magic.services.techniques import resist_place_for_affinities  # noqa: PLC0415
    from world.magic.types.pull import pull_payer  # noqa: PLC0415

    payers = declaration.payers()
    rolled = resist_place_for_affinities(
        sheet.character,
        {pull_payer(thread, payers).affinity_id for thread in threads},
        pull_only=not cast_follows,
    )
    if rolls is not None:
        rolls.place_resists.extend(rolled)
        rolls.worth_by_affinity.update(pull_result.worth_by_affinity)
    return pull_flat_bonus


def _resolve_pc_resisting(
    action_request: SceneActionRequest,
    target_persona: Persona,
    *,
    difficulty: int,
    context: ResolutionContext,
    resist_effort: str,
) -> EnhancedSceneActionResult:
    """#4418: an NPC acting on a PC never rolls.

    The PC rolls the template's resist check against the NPC's rating
    (``difficulty``), with their own modifiers and their declared resist effort; the
    mirrored outcome drives the template's consequence pool from the NPC's side.
    """
    from world.checks.services import collect_check_modifiers  # noqa: PLC0415
    from world.conditions.services import spend_contributing_conditions  # noqa: PLC0415

    action_template = action_request.action_template
    resist_breakdown = collect_check_modifiers(
        target_persona.character_sheet,
        action_template.resist_check_type,
        scene=action_request.scene,
    )
    action_resolution = start_resisted_action_resolution(
        initiator=context.character,
        resister=target_persona.character_sheet.character,
        template=action_template,
        target_difficulty=difficulty,
        context=context,
        effort_level=resist_effort or None,
        extra_modifiers=resist_breakdown.extra_modifiers_total,
        breakdown=resist_breakdown,
    )
    # The resister's roll happened at once above, so their once-only terms are used (#4584).
    spend_contributing_conditions(resist_breakdown)
    return EnhancedSceneActionResult(
        action_resolution=action_resolution,
        action_key=action_request.action_key,
        fury_committed=None,
    )


def _social_check_contributions(
    action_request: SceneActionRequest,
    target_persona: Persona,
    favor: ModifierContribution | None,
    *,
    settles_allegiance: bool,
) -> list[ModifierContribution]:
    """Combine the directed relationship, allegiance and declared favor modifiers."""
    from world.relationships.services import relationship_gated_contributions  # noqa: PLC0415

    gated = relationship_gated_contributions(
        perceiver=target_persona.character_sheet,
        perceived=action_request.initiator_persona.character_sheet,
        perceiver_face=target_persona,
        perceived_face=action_request.initiator_persona,
    )
    if settles_allegiance:
        from world.npc_services.allegiance_outcomes import (  # noqa: PLC0415
            settle_contributions,
        )

        gated = [*gated, *settle_contributions(target_persona.character_sheet.character)]
    if favor is not None:
        gated = [*gated, favor]
    return gated


def _scene_action_difficulty(action_request: SceneActionRequest, override: int | None) -> int:
    """Use a per-target override when present, otherwise the chosen word in this scene."""
    if override is not None:
        return override
    from world.scenes.social_difficulty import points_in_scene  # noqa: PLC0415

    return points_in_scene(action_request, action_request.scene)


def _scene_action_favor(
    action_request: SceneActionRequest, pc_resists: bool
) -> ModifierContribution | None:
    """Only an acting character's own roll receives a declared invocation."""
    from world.scenes.favor_invocation import declared_invocation_contribution  # noqa: PLC0415

    return None if pc_resists else declared_invocation_contribution(action_request)


def _technique_modifier_collector(
    action_request: SceneActionRequest,
    check_type: CheckType,
    technique_terms: Sequence[ExtraTraitTerm],
) -> Callable[[], ModifierBreakdown]:
    """What a technique-enhanced action's roll folds in, gathered when the cast resolves.

    Gathered then and not now (#3771), so the roll sees a place condition's new stage and the
    conditions the cast itself lays. ``_resolve_enhanced_action`` calls it and spends the
    once-only terms it returns.
    """
    from world.checks.services import collect_check_modifiers  # noqa: PLC0415
    from world.magic.services.surroundings import surroundings_contributions  # noqa: PLC0415

    sheet = action_request.initiator_persona.character_sheet

    def _collect() -> ModifierBreakdown:
        return collect_check_modifiers(
            sheet,
            check_type,
            scene=action_request.scene,
            extra_traits=technique_terms,
            # #5018: a surroundings restriction the room fails is a named penalty.
            extra_contributions=surroundings_contributions(
                sheet.character, action_request.technique
            ),
        )

    return _collect


def _finish_uncast_pull(
    action_request: SceneActionRequest,
    pull_rolls: SocialPullRolls,
    *,
    pc_resists: bool,
) -> None:
    """Settle a pull's place resists when no cast follows it (#3771): a place's harm lands
    now and the rolls are told."""
    if not pull_rolls.place_resists:
        return
    if not (pc_resists or action_request.technique is None):
        return
    from world.magic.services.place_conditions import finish_place_resists  # noqa: PLC0415

    finish_place_resists(
        action_request.initiator_persona.character_sheet.character, pull_rolls.place_resists
    )


def _open_request_check_context(
    action_request: SceneActionRequest, check_type: CheckType | None
) -> OpenedCheckContext | None:
    """Open the check context the request carries, as its roll happens (#5381).

    None when the request carries none, which is every request made before #5381 and
    every later target of a request whose first roll already used it. The goal's bonus is
    drawn and the reverie taken here, never when the action was declared.
    """
    from world.quirks.check_context import open_stored_check_context  # noqa: PLC0415

    return open_stored_check_context(
        action_request.initiator_persona.character_sheet,
        check_type=check_type,
        scene_action_request=action_request,
    )


def _settle_request_check_context(
    opened: OpenedCheckContext | None,
    action_request: SceneActionRequest,
    result: EnhancedSceneActionResult,
    interaction: Interaction | None,
) -> None:
    """Record the roll an opened check context rode, once its result line exists (#5381).

    A resolution whose main check never rolled (a gate aborted it, or it paused) hands the
    context back to the request, with the reverie, for the action's next roll. What the
    context added to the resolution (the reverie's lift, the goal's bonus and the shifted
    difficulty) is taken back out of it too, so a paused resolution that resumes rolls
    without what was given back.
    """
    if opened is None:
        return
    from world.quirks.check_context import (  # noqa: PLC0415
        release_check_context,
        settle_check_context,
    )

    pending = result.action_resolution
    main = pending.main_result
    if main is None:
        release_check_context(opened, scene_action_request=action_request)
        pending.outcome_lift -= opened.outcome_lift
        pending.extra_modifiers -= opened.extra_modifiers
        pending.target_difficulty -= opened.difficulty_shift
        return
    settle_check_context(
        opened, main.check_result, interaction=interaction, ephemeral=interaction is None
    )


def _technique_terms_and_collector(
    action_request: SceneActionRequest,
    action_template: ActionTemplate,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, whatever its typeclass
) -> tuple[tuple[ExtraTraitTerm, ...], Callable[[], ModifierBreakdown] | None]:
    """The technique's skill term (#4450) and the collector of the modifiers its roll folds in.

    The template's own check type still rolls; the technique's skill rides along as one extra
    term. The collector is None when the template has no check type.
    """
    from world.magic.services.magic_skills import technique_skill_term  # noqa: PLC0415

    skill_term = technique_skill_term(character, action_request.technique)
    technique_terms = (skill_term,) if skill_term is not None else ()
    tech_check_type = action_template.check_type
    collect_modifiers = (
        None
        if tech_check_type is None
        else _technique_modifier_collector(action_request, tech_check_type, technique_terms)
    )
    return technique_terms, collect_modifiers


def _resolve_action_against_persona(  # noqa: PLR0913 - one target's inputs, keyword after two
    action_request: SceneActionRequest,
    target_persona: Persona,
    *,
    attempt: Attempt | None = None,
    difficulty_override: int | None = None,
    pull_flat_bonus: int = 0,
    resist_effort: str = "",
    pull_rolls: SocialPullRolls | None = None,
) -> tuple[EnhancedSceneActionResult, Interaction | None, int]:
    """Resolve ``action_request`` against ONE persona.

    Status bookkeeping is the caller's job (request.status for the primary,
    SceneActionTarget.status for additional targets), so this helper never
    writes a status field.

    Args:
        action_request: The action request being resolved.
        target_persona: The persona being targeted.
        difficulty_override: When provided, overrides the difficulty computed
            from ``action_request.difficulty_choice``. Task 4 (plausibility
            defender) supplies per-target values via this seam.
        pull_flat_bonus: FLAT_BONUS from a charged social pull (#1919), folded
            into the check's ``extra_modifiers`` on both the plain and the
            technique-enhanced branch. 0 when no pull was declared or the pull
            fizzled.
        resist_effort: The target's declared resist effort. Read only when the target
            is a PC resisting an NPC (#4418), where it is the PC's roll effort.
        pull_rolls: What the pull charged for this resolution rolled (#3771). A technique
            cast shares it; with no cast, a harmful resist of a place harms the initiator
            here.

    Returns:
        (result, result_interaction, difficulty) — difficulty is returned so
        callers can persist ``resolved_difficulty`` without recomputing.

    Raises:
        ValueError: If the request has no action_template set.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.checks.services import collect_check_modifiers  # noqa: PLC0415
    from world.fatigue.services import apply_fatigue, get_fatigue_penalty  # noqa: PLC0415

    difficulty = _scene_action_difficulty(action_request, difficulty_override)
    action_template = action_request.action_template
    if action_template is None:
        msg = f"Cannot resolve action '{action_request.action_key}': no ActionTemplate set."
        raise ValueError(msg)

    character = action_request.initiator_persona.character_sheet.character
    target_character = target_persona.character_sheet.character
    context = ResolutionContext(
        character=character, target=target_character, allow_main_consequences=attempt
    )
    # GAP (#2987): this context never sets participants, so a LEGEND_AWARD
    # consequence effect cannot fire from a scene action today regardless
    # (_legend_award raises on an empty participants list) - and even if it
    # did, ResolutionContext.interaction could not be set here yet, because
    # this pipeline's Interaction (_create_result_interaction, below) is not
    # created until AFTER start_action_resolution/apply_resolution has already
    # run. Wiring this path would need both a participants source and a
    # reordering of interaction creation ahead of effect application; combat's
    # per-round OUTCOME interaction already exists before its aftermath pool
    # fires, which is why that path (world.combat.services._apply_aftermath_rules)
    # is the one wired in this change.

    # Effort is a check-roll modifier (not a difficulty delta) applied on BOTH the
    # technique-enhanced and plain branches (#1293). It is orthogonal to the
    # technique's anima/intensity/fury levers, which scale cast power; the effort
    # cost axis is charged separately by apply_fatigue below.
    # #3066: threaded straight into perform_check's own effort_level parameter
    # (via start_action_resolution/_resolve_enhanced_action below) rather than
    # pre-folded into a check_modifiers total — perform_check applies
    # EFFORT_CHECK_MODIFIER internally exactly once, and effort_level is also
    # perform_check's own signal for check-based development-point accrual (#3039).
    effort_level = action_request.effort_level
    # Read the initiator's accumulated social fatigue penalty back into the check
    # roll (#2241). Combat already does this (combat/services.py:323-329); social
    # actions charged fatigue but never read it back, so repeated flirting had no
    # diminishing-returns teeth. The penalty is 0 when FRESH, and a share of a rank that grows as
    # fatigue accumulates — the "getting tired of this" effect.
    fatigue_penalty = get_fatigue_penalty(
        action_request.initiator_persona.character_sheet,
        ActionCategory.SOCIAL,
    )
    # #4333: a declared Call on favor rolls first (once per request) and its
    # labelled bonus joins this check.
    pc_resists = _pc_resists(action_request, target_persona)
    favor = _scene_action_favor(action_request, pc_resists)
    pull_rolls = pull_rolls or SocialPullRolls()
    _finish_uncast_pull(action_request, pull_rolls, pc_resists=pc_resists)
    # #5381: what the initiator says this roll is about, opened as the roll happens. A PC
    # resisting an NPC's action rolls the check herself, so the initiator's context waits.
    opened = (
        None
        if pc_resists
        else _open_request_check_context(action_request, action_template.check_type)
    )
    context_bonus = opened.extra_modifiers if opened is not None else 0
    rolled_difficulty = difficulty + (opened.difficulty_shift if opened is not None else 0)
    outcome_lift = opened.outcome_lift if opened is not None else 0
    if pc_resists:
        result = _resolve_pc_resisting(
            action_request,
            target_persona,
            difficulty=difficulty,
            context=context,
            resist_effort=resist_effort,
        )
    elif action_request.technique is not None:
        # Fold condition / rollmod / scene / equipment / fashion modifiers into
        # the technique branch's check roll through the shared seam — the plain
        # branch already does this at line 930. Without this, conditions are
        # structurally invisible to technique-enhanced social actions (#2697).
        #
        # The template's own check type still rolls; the technique's skill (#4450) rides
        # along as one extra term on both the modifier collection and the roll.
        technique_terms, collect_modifiers = _technique_terms_and_collector(
            action_request, action_template, character
        )

        result = _resolve_enhanced_action(
            character=character,
            technique=action_request.technique,
            action_template=action_template,
            action_key=action_request.action_key,
            difficulty=rolled_difficulty,
            context=context,
            effort_modifier=(
                fatigue_penalty + (favor.value if favor else 0) + pull_flat_bonus + context_bonus
            ),
            effort_level=effort_level,
            fury_commitment=action_request.fury_commitment,
            fury_resonance=action_request.fury_resonance,
            extra_traits=technique_terms,
            collect_modifiers=collect_modifiers,
            pull_rolls=pull_rolls,
            outcome_lift=outcome_lift,
        )
    else:
        # Plain (non-technique) actions do not use the fury lever; fury is a
        # technique-cast-only mechanic (its trade lands on the engagement before
        # use_technique reads runtime stats, #4738). The serializer rejects fury_commitment_id on
        # plain actions, so fury_commitment is always None here.
        #
        # Social/scene actions are always plain, and this is the ONE place they
        # enter the modifier seam: combat/challenge/vitals already funnel their
        # checks through collect_check_modifiers, but the social path did not, so
        # no condition / rollmod / scene / equipment / CHARACTER / fashion (and,
        # once scoped, allure — #1696) modifier reached a social check. Fold the
        # initiator's breakdown into extra_modifiers here, scene-scoped so the
        # perception-relative fashion bonus resolves (#512). The technique branch
        # collects its own modifiers downstream, so it is left untouched.
        # ActionTemplate.check_type is NOT NULL, so the action always has a check to
        # gather modifiers for.
        #
        # Directed relationship-gated modifiers (allure — #1696): when the TARGET holds a
        # gating relationship-condition toward the initiator (e.g. "Attracted To"), fold the
        # initiator's gated modifier (allure) in as a directed contribution — once per gating
        # condition, so "Very Attracted" stacks the double. Empty until #1697 seeds the
        # conditions + Flirt/Seduction wiring.
        gated = _social_check_contributions(
            action_request,
            target_persona,
            favor,
            settles_allegiance=action_template.settles_allegiance,
        )
        breakdown = collect_check_modifiers(
            action_request.initiator_persona.character_sheet,
            action_template.check_type,
            scene=action_request.scene,
            extra_contributions=gated,
        )
        action_resolution = start_action_resolution(
            character=character,
            template=action_template,
            target_difficulty=rolled_difficulty,
            context=context,
            extra_modifiers=(
                fatigue_penalty + breakdown.extra_modifiers_total + pull_flat_bonus + context_bonus
            ),
            effort_level=effort_level,
            breakdown=breakdown,
            outcome_lift=outcome_lift,
        )
        # Same rule as the technique branch.
        spend_or_defer_condition_uses(action_resolution, breakdown)
        result = EnhancedSceneActionResult(
            action_resolution=action_resolution,
            action_key=action_request.action_key,
            fury_committed=None,
        )

    # #1748: fire any pending decisive-check marker after a social check resolves.
    if attempt is not None and result.action_resolution.main_result is not None:
        result.progress = attempt.projection()
    if attempt is None or attempt.permits("decisive"):
        _maybe_fire_decisive(action_request, result)

    # Charge social fatigue once per target resolved. Multi-target casts charge
    # the initiator per-target — this is the intended per-target-independent model.
    apply_fatigue(
        action_request.initiator_persona.character_sheet,
        ActionCategory.SOCIAL,
        action_template.social_fatigue_cost,
        action_request.effort_level,
    )

    _apply_target_effects(
        action_request,
        target_persona,
        result,
        attempt,
        settles_allegiance=action_template.settles_allegiance,
    )

    result_interaction = _create_result_interaction(
        action_request=action_request,
        result=result,
        target_persona=target_persona,
        fury_committed=result.fury_committed,
    )
    _settle_request_check_context(opened, action_request, result, result_interaction)
    # #3771: after the result line, which was registered to go out on commit first.
    tell_deferred_place_resists(character, result.technique_result)
    return result, result_interaction, difficulty


def _apply_target_effects(
    action_request: SceneActionRequest,
    target_persona: Persona,
    result: EnhancedSceneActionResult,
    attempt: Attempt | None,
    *,
    settles_allegiance: bool,
) -> None:
    from world.npc_services.social_disposition import (  # noqa: PLC0415
        apply_social_disposition_delta,
    )

    character = action_request.initiator_persona.character_sheet.character
    target_character = target_persona.character_sheet.character
    # Apply inherent target effects, such as RestoreSense removing Berserk (#1172).
    if attempt is None or attempt.permits("target_effects"):
        _dispatch_action_effects(action_request, character, target_character)

    if settles_allegiance and result.action_resolution.main_result is not None:
        from world.npc_services.allegiance_outcomes import settle_allegiance  # noqa: PLC0415

        settle_allegiance(
            target=target_character,
            actor=character,
            check_result=result.action_resolution.main_result.check_result,
            scene=action_request.scene,
        )

    if attempt is None or attempt.permits("disposition"):
        result.disposition_message = apply_social_disposition_delta(
            character, target_persona.pk, result.action_resolution
        )


def _award_kindled_deeds_for_action(
    action_request: SceneActionRequest, result: EnhancedSceneActionResult
) -> None:
    """Earn the initiator the resonances this act feeds (#5124), once, after its roll is final.

    Called for the request's primary target only, so a multi-target action earns once per act,
    not once per target. A technique-enhanced action is a TECHNIQUE act and any other is a
    SOCIAL act; a beneficial technique on someone else aids them. A PC resisting an NPC's action
    did not act, and a paused or unrolled resolution earns nothing.
    """
    from actions.registry import get_action  # noqa: PLC0415
    from world.magic.services.kindling import award_scene_act  # noqa: PLC0415

    main = result.action_resolution.main_result
    if main is None or _pc_resists(action_request, action_request.target_persona):
        return
    action_obj = get_action(action_request.action_key)
    award_scene_act(
        action_request.initiator_persona.character_sheet,
        action_request.target_persona.character_sheet,
        action_request.technique,
        main.check_result.outcome,
        action_name=action_obj.name if action_obj is not None else action_request.action_key,
        check_type=main.check_result.check_type,
        extra_traits=result.action_resolution.extra_traits,
    )


def _link_recorded_act_to_tagged_check(
    action_request: SceneActionRequest, result_interaction: Interaction | None
) -> None:
    """Point the roll's tagged check at the act the same roll recorded (#5381 call 89)."""
    if result_interaction is None or result_interaction.is_unstored:
        return
    if not result_interaction.cached_tagged_checks:
        return
    from world.quirks.check_context import link_recorded_act_on  # noqa: PLC0415

    link_recorded_act_on(action_request.initiator_persona.character_sheet, result_interaction)


def _resolve_standard_action(  # noqa: PLR0913
    action_request: SceneActionRequest,
    *,
    attempt: Attempt | None = None,
    difficulty_override: int | None = None,
    pull_flat_bonus: int = 0,
    fizzle_note: str | None = None,
    pull_rolls: SocialPullRolls | None = None,
) -> EnhancedSceneActionResult:
    """Resolve the request against its primary target inside a transaction."""
    with transaction.atomic():
        result, result_interaction, difficulty = _resolve_action_against_persona(
            action_request,
            action_request.target_persona,
            attempt=attempt,
            difficulty_override=difficulty_override,
            pull_flat_bonus=pull_flat_bonus,
            resist_effort=action_request.resist_effort_level,
            pull_rolls=pull_rolls,
        )
        if attempt is None or attempt.permits("target_effects"):
            _award_kindled_deeds_for_action(action_request, result)
        _link_recorded_act_to_tagged_check(action_request, result_interaction)
        action_request.status = ActionRequestStatus.RESOLVED
        action_request.resolved_at = timezone.now()
        action_request.resolved_difficulty = difficulty
        action_request.save(update_fields=["status", "resolved_at", "resolved_difficulty"])
        if result_interaction is not None:
            action_request.result_interaction = result_interaction.stored
            action_request.save(update_fields=["result_interaction"])
    if fizzle_note is not None:
        result.fizzle_note = fizzle_note
    return result


def _accrue_engagement_for_persona(
    action_request: SceneActionRequest,
    persona: Persona,
    band: str,
) -> None:
    """Accrue graded good-sport credit for ``persona`` accepting an action request.

    Skips when:
    - The target or the initiator is a story NPC, even one a GM or Guide is playing
      (#4418, ADR-4418): good-sport credit is between player characters.
    - The persona's character has no linked account (offline or unplayed).
    - The initiator has no account.
    - The initiator and target share the same account (self-target — no farming).
    """
    if _persona_is_npc(persona) or _persona_is_npc(action_request.initiator_persona):
        return
    target_character = persona.character_sheet.character
    target_account = target_character.db_account
    if target_account is None:
        return
    initiator_character = action_request.initiator_persona.character_sheet.character
    initiator_account = initiator_character.db_account
    if initiator_account is None or initiator_account == target_account:
        return
    category = _get_social_engagement_category()
    pts = Decimal(category.default_amount) * KudosDifficultyWeight.weight_for(band)
    accrue(target_account, initiator_account, pts)


def _accrue_engagement_for_primary(action_request: SceneActionRequest) -> None:
    """Accrue graded good-sport credit for the primary target of an action request.

    Skips when the target persona is absent (standalone casts allow no-target).
    Delegates the per-persona accrual rule to ``_accrue_engagement_for_persona``.
    """
    if action_request.target_persona is None:
        return
    _accrue_engagement_for_persona(
        action_request, action_request.target_persona, band=action_request.difficulty_choice
    )


def _persona_is_npc(persona: Persona) -> bool:
    """True when this persona's character is not a player character (#4418, ADR-4418).

    NPC-ness follows the character, not who plays it: a story NPC on the NPC shelf
    reads True while a GM or Guide plays it, and gets no consent prompt. A character
    nobody holds also reads True. "PC targets stay PENDING" means player-character,
    not "online right now" -- an offline PC's consent request must still wait for
    them, not auto-resolve as if they were an NPC. ``character.db_account`` is the wrong proxy for
    that: Evennia's ``unpuppet_object`` clears it the moment nobody is
    actively connected, so an offline PC would read as an NPC under it (#4091
    task 12 fix round 2). ``is_player_character`` also accepts an active
    ``RosterTenure``, which is offline-safe.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    return not is_player_character(persona.character_sheet)


def _target_answers_for_itself(persona: Persona) -> bool:
    """True when this TARGET is asked before an action lands on it (#5439, ADR-5439).

    A player character, and a story NPC that a staff account plays
    (``answers_for_itself``). Such a target's request stays PENDING, its consent settings
    are read, and it picks its own difficulty and resist effort. Every other story NPC, and a
    character nobody holds, takes the action at once (ADR-4418).

    Ask this about the target only. The initiator's side keeps ``_persona_is_npc``: a
    staff-held story NPC still acts as an NPC, so a player character resists what it does.
    """
    from world.roster.services.activity import answers_for_itself  # noqa: PLC0415

    return answers_for_itself(persona.character_sheet)


def _deny_action_target(action_target: SceneActionTarget, blacklist_actor: bool) -> None:
    """Mark an action target row as denied, optionally blacklisting the initiator."""
    action_target.status = ActionRequestStatus.DENIED
    action_target.resolved_at = timezone.now()
    action_target.save(update_fields=["status", "resolved_at"])
    if blacklist_actor:
        _blacklist_initiator_for_denier(action_target.action_request, action_target.target_persona)


def _compute_target_difficulty_override(
    action_request: SceneActionRequest,
    action_target: SceneActionTarget,
    resist_effort: str,
) -> int:
    """Compute the difficulty override for an accepted target row.

    Persists the defender's plausibility band on the target row, then passes it
    as difficulty_override so the per-target band is used for resolution (the
    target's band lives on SceneActionTarget, not the request). Applies resist
    fatigue when a resist effort is supplied.
    """
    if _pc_resists(action_request, action_target.target_persona):
        return _resisted_difficulty(
            action_request, action_target.target_persona.character_sheet, resist_effort
        )
    from world.scenes.social_difficulty import (  # noqa: PLC0415
        points_against_target,
        resolved_difficulty_word,
    )

    word = resolved_difficulty_word(
        action_request=action_request,
        difficulty_choice=action_target.difficulty_choice,
        target_sheet=action_target.target_persona.character_sheet,
    )
    if resist_effort:
        from actions.constants import ActionCategory  # noqa: PLC0415
        from world.checks.services import compute_resist_increment  # noqa: PLC0415
        from world.fatigue.services import apply_fatigue  # noqa: PLC0415

        increment = compute_resist_increment(
            action_target.target_persona.character_sheet.character,
            resist_effort,
            # #3066: the defender declared this effort (fatigue is about to be
            # charged for it below) — award them Composure dev points for it too.
            award_development=True,
        )
        apply_fatigue(
            action_target.target_persona.character_sheet,
            ActionCategory.SOCIAL,
            RESIST_FATIGUE_BASE,
            resist_effort,
        )
    else:
        increment = _npc_passive_resist_increment(action_target.target_persona)
    base, increment = points_against_target(
        action_request,
        word,
        action_target.target_persona.character_sheet.character,
        increment,
    )
    return _graded_scene_difficulty(
        action_request=action_request,
        target_persona=action_target.target_persona,
        base=base,
        increment=increment,
    )


def _charge_target_pull_flat_bonus(
    action_request: SceneActionRequest,
    target_persona: Persona,
) -> tuple[int, SocialPullRolls]:
    """Retrieve the pull flat bonus for an additional target (idempotent).

    Returns the bonus and what the pull rolled, which is empty unless this call is the one
    that charged it (#3771).

    #1919: The primary resolution or an earlier NPC auto-resolve may have
    already charged it. Returns 0 when no declaration exists or it already
    fizzled (the primary charge's fizzle note already covers the request).
    """
    pull_flat_bonus = 0
    rolls = SocialPullRolls()
    action_template = action_request.action_template
    if action_template is not None and action_template.check_type_id is not None:
        from world.magic.exceptions import (  # noqa: PLC0415
            MagicError,
            ProtagonismLockedError,
        )

        try:
            pull_flat_bonus = _charge_social_pull(
                action_request=action_request,
                check_type=action_template.check_type,
                rolls=rolls,
                cast_follows=_cast_follows_pull(action_request, target_persona),
            )
        except (MagicError, ProtagonismLockedError):
            # Already fizzled on the primary charge; no bonus for this target.
            pull_flat_bonus = 0
    return pull_flat_bonus, rolls


def respond_to_action_target(
    *,
    action_target: SceneActionTarget,
    decision: str,
    difficulty: str | None = None,
    resist_effort: str = "",
    blacklist_actor: bool = False,
) -> EnhancedSceneActionResult | None:
    """Consent + resolution for ONE additional target row. Never touches siblings.

    Args:
        action_target: The SceneActionTarget row to resolve.
        decision: ConsentDecision value (ACCEPT or DENY).
        difficulty: Optional DifficultyChoice value supplied by the defender at
            consent. When present, stored on the target row and used as the
            difficulty_override for resolution (Task 4 — per-target plausibility).
        resist_effort: Optional EffortLevel value for the defender's active
            resistance. Stored on the target row; increment applied in a later task.
        blacklist_actor: On DENY, also add the initiator to this target's antagonism
            blacklist for the action's category (#1698). Ignored on ACCEPT.

    Returns:
        EnhancedSceneActionResult if accepted and resolved. None if denied, already
        resolved, or any other non-PENDING/non-ACCEPT state.
    """
    if action_target.status != ActionRequestStatus.PENDING:
        return None
    if decision == ConsentDecision.DENY:
        if request_is_resist_only(action_target.action_request, action_target.target_persona):
            raise ResistOnlyError(ResistOnlyError.user_message)
        _deny_action_target(action_target, blacklist_actor)
        return None
    if decision == ConsentDecision.ACCEPT:
        action_request = action_target.action_request
        with transaction.atomic():
            if difficulty is not None:
                action_target.difficulty_choice = difficulty
            action_target.resist_effort_level = resist_effort
            difficulty_override = _compute_target_difficulty_override(
                action_request, action_target, resist_effort
            )
            pull_flat_bonus, pull_rolls = _charge_target_pull_flat_bonus(
                action_request, action_target.target_persona
            )
            result, result_interaction, resolved_difficulty = _resolve_action_against_persona(
                action_request,
                action_target.target_persona,
                difficulty_override=difficulty_override,
                pull_flat_bonus=pull_flat_bonus,
                resist_effort=resist_effort,
                pull_rolls=pull_rolls,
            )
            action_target.status = ActionRequestStatus.RESOLVED
            action_target.resolved_at = timezone.now()
            action_target.resolved_difficulty = resolved_difficulty
            action_target.result_interaction = (
                result_interaction.stored if result_interaction is not None else None
            )
            _accrue_engagement_for_persona(
                action_request, action_target.target_persona, band=action_target.difficulty_choice
            )
            action_target.save(
                update_fields=[
                    "status",
                    "resolved_at",
                    "resolved_difficulty",
                    "result_interaction",
                    "difficulty_choice",
                    "resist_effort_level",
                ]
            )
            # Per-target resolver invocation (#1178): fire the registered resolver for
            # THIS target's result, symmetric with respond_to_action_request (:340).
            # Runs once per accepted target; resolvers registered for multi-target
            # actions must keep cast-level side-effects idempotent. result is None only
            # for hostile consent-accepts (empty action_key → no resolver).
            _invoke_action_resolver(action_request, result)
        return result
    return None


def _request_is_resolvable(action_request: SceneActionRequest) -> bool:
    """True when accepting this request has a real resolution path.

    Mirrors ``_resolve_accepted_action_request``'s own dispatch (custom resolver,
    standalone cast, or a real ``ActionTemplate``). Guards auto-resolve-at-dispatch
    from raising ``ValueError`` on a data/fixture gap (a request whose action_key has
    no matching template) — that ValueError is a real validation signal for the
    ``respond()`` endpoint (a human explicitly consenting to a broken request), but
    auto-resolve-at-creation has no human in the loop to show it to, so it should
    silently leave the request PENDING instead, exactly as it did before #2214.
    """
    return (
        action_request.action_key in CUSTOM_ACTION_RESOLVERS
        or action_request.is_standalone_cast
        or action_request.action_template is not None
        or _is_ritual_with_own_check(action_request)
    )


def _is_ritual_with_own_check(action_request: SceneActionRequest) -> bool:
    """True for an Anima ritual request (#5181): it has no ActionTemplate and rolls the check
    snapshotted from the ritual itself."""
    from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
        is_templateless_ritual_request,
    )

    return is_templateless_ritual_request(action_request)


def _auto_resolve_npc_targets(
    action_request: SceneActionRequest,
) -> EnhancedSceneActionResult | None:
    """Resolve NPC targets immediately at dispatch; a target that answers for itself stays
    PENDING: a player character, or a Story NPC a staff account holds (#5439).

    The primary target (if present, NPC, and resolvable) is resolved via
    ``respond_to_action_request``, whose result is returned to the caller (#2214 — the
    primary's disposition/check result needs to reach ``create_action_request``'s caller).
    Each NPC additional-target row is resolved via ``respond_to_action_target`` as before;
    those per-row results are intentionally not collected here (#2214 non-goal — surfacing
    them needs a list-shaped response, a separate concern). PC targets, and any target whose
    request isn't resolvable yet (see ``_request_is_resolvable``), are left PENDING.
    """
    primary = action_request.target_persona
    result: EnhancedSceneActionResult | None = None
    if (
        primary is not None
        and not _target_answers_for_itself(primary)
        and _request_is_resolvable(action_request)
    ):
        result = respond_to_action_request(
            action_request=action_request, decision=ConsentDecision.ACCEPT
        )
    for row in action_request.additional_targets.filter(status=ActionRequestStatus.PENDING):
        if not _target_answers_for_itself(row.target_persona) and _request_is_resolvable(
            action_request
        ):
            respond_to_action_target(action_target=row, decision=ConsentDecision.ACCEPT)
    return result


def _resolve_enhanced_action(  # noqa: PLR0913
    *,
    character: ObjectDB,
    technique: Technique,
    action_template: ActionTemplate,
    action_key: str,
    difficulty: int,
    context: ResolutionContext,
    effort_modifier: int = 0,
    effort_level: str | None = None,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    collect_modifiers: Callable[[], ModifierBreakdown] | None = None,
    pull_rolls: SocialPullRolls | None = None,
    outcome_lift: int = 0,
) -> EnhancedSceneActionResult:
    """Resolve a technique-enhanced social action via use_technique().

    Wraps start_action_resolution in use_technique() so that anima deduction,
    Soulfray accumulation, and control mishap evaluation all run around the
    standard action pipeline.

    Args:
        character: The character performing the action.
        technique: The technique being applied.
        action_template: The ActionTemplate defining the action steps.
        action_key: The action key (e.g. "flirt").
        difficulty: The resolved numeric difficulty.
        context: Resolution context carrying character data.
        effort_modifier: Non-effort check-roll modifier (fatigue penalty, favor and
            pull bonus), applied as extra_modifiers on the inner start_action_resolution —
            parity with the plain/area branches (#1293). Effort itself is NOT
            folded in here (#3066) — see effort_level.
        effort_level: The caller's EffortLevel string value, threaded straight
            into start_action_resolution's own effort_level parameter so
            perform_check applies EFFORT_CHECK_MODIFIER exactly once and
            awards check-based development points (#3039) for it.
        fury_commitment: Optional FuryTier the player declared.
        fury_resonance: the kindled Resonance she gives in to (its strength caps the tier).
        extra_traits: Skill terms the action's main check adds (#4450), passed to
            start_action_resolution. The caller's ``collect_modifiers`` matches them.
        collect_modifiers: Gathers the check's condition/rollmod/scene/equipment
            modifiers. Called when the cast resolves (#3771), so a cast stopped before
            its roll collects and spends nothing.
        pull_rolls: What the action's pull rolled as it was paid (#3771): its resists of a
            place and its affinity checks, which the cast shares.
        outcome_lift: Tiers the main check's result is lifted (#5381): 1 when the
            initiator spent a reverie on this roll. Passed to start_action_resolution.

    Returns:
        EnhancedSceneActionResult with both action_resolution and technique_result.
    """
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.cast_threads import applicable_threads_for_cast  # noqa: PLC0415
    from world.magic.services.fury import fury_cast_for  # noqa: PLC0415
    from world.magic.types.magic_skills import CastCheck  # noqa: PLC0415

    # The pull context follows what this action rolls: the template's check traits plus the
    # technique skill term, not the magic check her Path gives a technique used on its own
    # (#4450, #5394).
    action_cast_check = CastCheck(
        check_type=action_template.check_type, extra_traits=tuple(extra_traits)
    )
    applicable_threads = applicable_threads_for_cast(
        character, technique, cast_pull=cast_pull, cast_check=action_cast_check
    )

    # Runs inside use_technique, after its gates, so only a cast that goes off pays (#4738).
    fury = fury_cast_for(
        character=character,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        source_technique=technique,
    )

    pull_rolls = pull_rolls or SocialPullRolls()

    def _resolve_fn(
        *,
        power: int,  # noqa: ARG001 - use_technique's resolve_fn contract
        ledger: PowerLedger,  # noqa: ARG001
        extra_modifiers: int = 0,
    ) -> PendingActionResolution:
        breakdown = collect_modifiers() if collect_modifiers is not None else None
        collected = breakdown.extra_modifiers_total if breakdown is not None else 0
        resolution = start_action_resolution(
            character=character,
            template=action_template,
            target_difficulty=difficulty,
            context=context,
            extra_modifiers=effort_modifier + collected + extra_modifiers,
            effort_level=effort_level,
            extra_traits=extra_traits,
            breakdown=breakdown,
            outcome_lift=outcome_lift,
        )
        # Spend when the main check rolled; a resolution that paused before it carries
        # the ids and its resume spends them, one a failed gate aborted spends nothing (#4584).
        if breakdown is not None:
            spend_or_defer_condition_uses(resolution, breakdown)
        return resolution

    technique_result = use_technique(
        character=character,
        technique=technique,
        fury=fury,
        resolve_fn=_resolve_fn,
        confirm_soulfray_risk=True,
        applicable_threads=applicable_threads,
        cast_pull=cast_pull,
        pull_target=context.target,
        # The pull's involved traits follow this action's roll, not her Path's magic check.
        cast_check=action_cast_check,
        burn_power_enabled=False,
        # #4089: the Soulfray wheel is played by _create_result_interaction, after
        # this action's own wheels. Its only caller always reaches it.
        defer_soulfray_reveal=True,
        prior_place_resists=pull_rolls.place_resists,
        prior_worth_by_affinity=pull_rolls.worth_by_affinity,
        # Soulfray kills only in combat encounters (#4098 fix round 2) — a
        # technique-enhanced social action is never a CombatEncounter, so a
        # character_loss Soulfray consequence can never be selected here.
        lethal=False,
        # #3771: sent by _resolve_action_against_persona, after the result line.
        defer_place_lines=True,
    )

    resolution_result: PendingActionResolution = technique_result.resolution_result  # type: ignore[assignment]
    return EnhancedSceneActionResult(
        action_resolution=resolution_result,
        action_key=action_key,
        technique_result=technique_result,
        fury_committed=fury.realized_tier if fury else None,
    )


def _route_like_source_interaction(
    action_request: SceneActionRequest,
    receivers: list[Persona],
) -> tuple[str, Place | None, list[Persona] | None] | None:
    """Route a result to the readers of the interaction its action was sent with (#5381).

    Returns None when the request has no stored interaction, or when that interaction was
    heard by the whole room, so the caller falls back to the action's own default. The
    people told are the ones recorded as having received the interaction, not whoever
    stands at the place when the target answers.
    """
    source = action_request.source_interaction
    if source is None:
        return None
    heard = [row.persona for row in source.receivers.select_related("persona")]
    # The target answered the prompt, so the target is always told the result.
    told = heard + [persona for persona in receivers if persona not in heard]
    if source.mode == InteractionMode.WHISPER:
        return InteractionMode.WHISPER, None, told
    if source.mode == InteractionMode.MUTTER:
        return InteractionMode.MUTTER, None, told
    if source.place_id is not None:
        # receivers=None lets create_interaction read the place's presence, which is the
        # only audience left to name when the interaction stored no receiver rows.
        return InteractionMode.ACTION, source.place, told if heard else None
    return None


def _source_interaction_decides(
    action_request: SceneActionRequest,
    carried: tuple[str, Place | None, list[Persona] | None],
) -> bool:
    """Whether the interaction's own audience routes the result, not the request's delivery.

    It does when the request names no delivery. It also does when the request names the
    delivery the interaction already implies and no receivers of its own: the composer
    sends "whisper" or "table talk" with an action written in that mode, so that a scene
    which stores no interaction is covered too, and where the interaction is stored its
    recorded receivers are the better answer.
    """
    requested = action_request.delivery
    if not requested:
        return True
    if action_request.delivery_receivers.exists():
        return False
    mode, place, _told = carried
    if requested == ActionDelivery.WHISPER:
        return mode == InteractionMode.WHISPER
    if requested == ActionDelivery.TABLE_TALK:
        return place is not None
    return False


def _route_delivery(
    action_request: SceneActionRequest,
    receivers: list[Persona],
) -> tuple[str, Place | None, list[Persona] | None]:
    """Map the resolved delivery onto (mode, place, receivers) (#903).

    Invariant (from #900): the persisted log never shows more than the room
    heard — WHISPER mode and place scoping are receiver-scoped in feed +
    detail, so routing here is the whole privacy story.

    A request that names no delivery and was sent with a whisper, a mutter or table talk
    is routed like that interaction (#5381): its result reaches the people who read the
    interaction and nobody else. A pose or say to the room decides nothing, so the
    action's own default still applies there. The composer also names "whisper" or
    "table talk" on an action written in that mode (``_source_interaction_decides``).
    """
    carried = _route_like_source_interaction(action_request, receivers)
    if carried is not None and _source_interaction_decides(action_request, carried):
        return carried
    delivery = resolve_delivery(
        requested=action_request.delivery,
        template=action_request.action_template,
    )
    if delivery == ActionDelivery.WHISPER:
        explicit = list(action_request.delivery_receivers.all())
        return InteractionMode.WHISPER, None, explicit or receivers
    if delivery == ActionDelivery.MUTTER:
        # #905: the full result is receiver-scoped like a whisper; the
        # public fragment is emitted by _create_result_interaction.
        explicit = list(action_request.delivery_receivers.all())
        return InteractionMode.MUTTER, None, explicit or receivers
    if delivery == ActionDelivery.TABLE_TALK:
        place = kept_place_for(action_request.initiator_persona)
        if place is not None:
            # receivers=None (not []) → create_interaction auto-populates the
            # audience from PlacePresence. The distinction is load-bearing.
            return InteractionMode.ACTION, place, None
        # Place gone between create and resolution → stay a public pose.
        # Never silently narrows a whisper; only widens a missing table.
    # A row the room heard names its target as a target persona, never as a receiver: a
    # receiver row makes the feed treat the row as directed, so a bystander the live push
    # reached would find it gone on a refetch (and be refused marking it read).
    return InteractionMode.ACTION, None, []


def _area_outcome_content(
    *,
    action_request: SceneActionRequest,
    outcome_name: str,
) -> str:
    """Build the content line for an area action (no target persona).

    A telling always names its tale (#902) — listeners can't learn a deed the
    echo never identifies. Renders the outcome name alone (e.g. "Success",
    "Partial Success") — a bare success_level polarity word doesn't belong in
    front of it, since a Partial Success is success_level 0 and would otherwise
    read as "Failure (Partial Success)" (#3807 Part B).
    """
    initiator_name = action_request.initiator_persona.name
    action_key = action_request.action_key
    if action_request.spread_deed_target is not None:
        outcome_line = (
            f"{initiator_name} spreads the tale of "
            f"«{action_request.spread_deed_target.title}»: {outcome_name}"
        )
    else:
        outcome_line = f"{initiator_name} ({action_key}): {outcome_name}"
    return (
        f"{action_request.pose_text}\n{outcome_line}" if action_request.pose_text else outcome_line
    )


def _targeted_outcome_content(
    *,
    action_request: SceneActionRequest,
    result: EnhancedSceneActionResult,
    target_name: str,
    outcome_name: str,
) -> str:
    """Build the content line for a targeted action (technique-aware).

    Renders the outcome name alone — see ``_area_outcome_content`` for why a
    success_level polarity word never precedes it (#3807 Part B). The technique
    branch keeps its ``[Anima: N]`` suffix and the fizzle note.
    """
    initiator_name = action_request.initiator_persona.name
    action_key = action_request.action_key
    if result.technique_result is not None and action_request.technique is not None:
        technique_name = action_request.technique.name
        anima_spent = result.technique_result.anima_cost.effective_cost
        content = (
            f"{initiator_name} uses {technique_name} to {action_key} {target_name}: "
            f"{outcome_name} [Anima: {anima_spent}]"
        )
    else:
        content = f"{initiator_name} attempts to {action_key} {target_name}: {outcome_name}"
    if result.progress:
        from world.scenes.persuasion import describe  # noqa: PLC0415

        content += " " + describe(result.progress)
    # #1919: Append a fizzle note when the thread pull failed at charge time.
    if result.fizzle_note:
        content += f" — {result.fizzle_note}"
    return content


def _resolution_steps(
    *,
    resolution: PendingActionResolution | None,
    check_result: CheckResult | None,
) -> list:
    """Return gate and main steps in the order players experienced them."""
    if resolution is not None:
        steps = [*resolution.gate_results]
        if resolution.main_result is not None:
            steps.append(resolution.main_result)
        return steps
    if check_result is None:
        return []
    return [
        SimpleNamespace(
            check_result=check_result,
            rolled_check_result=None,
            consequence_pool_id=None,
            consequence_id=None,
            hidden_consequence_ids=frozenset(),
        )
    ]


def _step_wheel_inputs(
    step: StepResult,
) -> tuple[CheckResult, list[WeightedConsequence], WeightedConsequence | None]:
    """The roll, pool rows and selected row the wheel shows for one step.

    A resisted step shows the resister's own roll and no pool rows: the pool's outcomes are
    on the acting side, not on the resister's chart.
    """
    if step.rolled_check_result is not None:
        return step.rolled_check_result, [], None
    from actions.models import ConsequencePool  # noqa: PLC0415

    pool = (
        ConsequencePool.objects.filter(pk=step.consequence_pool_id).first()
        if step.consequence_pool_id is not None
        else None
    )
    rows = pool_rows(pool)
    selected = next(
        (row for row in rows if step.consequence_id is not None and row.pk == step.consequence_id),
        None,
    )
    return step.check_result, rows, selected


def _schedule_check_outcome_theater(  # noqa: PLR0913 - one keyword per wheel source
    *,
    action_request: SceneActionRequest,
    check_result: CheckResult | None,
    initiator_character: ObjectDB,
    target_character: ObjectDB | None,
    interaction: Interaction,
    resolution: PendingActionResolution | None = None,
    soulfray_reveal: SoulfrayReveal | None = None,
) -> None:
    """Deliver one wheel per rolled step of an action resolution, on commit.

    Each gate and the main step is a separate check with its own wheel. A wheel reaches
    everyone ``interaction`` reaches. A resisted step is rolled by its target, who is the
    roller on that wheel.

    ``soulfray_reveal`` is the caster's held Soulfray stage wheel (#4089): it plays
    last, through ``interaction``, and is sent even when the action itself has no wheel.
    """
    steps = _resolution_steps(resolution=resolution, check_result=check_result)
    if not steps and soulfray_reveal is None:
        return

    is_social_action = (
        action_request.action_template_id is not None
        and action_request.action_template.category == ActionCategory.SOCIAL
    )

    for step in steps:
        resisted = step.rolled_check_result is not None
        roller = (target_character or initiator_character) if resisted else initiator_character
        rolled, rows, selected = _step_wheel_inputs(step)
        deliver_wheel(
            # An action with no template is titled by its check, never by its action key.
            title=(
                action_request.action_template.name
                if action_request.action_template_id is not None
                else rolled.check_type.public_name
            ),
            check_result=rolled,
            rows=rows,
            selected=selected,
            landed_outcome=rolled.outcome if resisted else step.check_result.outcome,
            hidden_ids=step.hidden_consequence_ids,
            roller=roller,
            interaction=interaction,
            location=initiator_character.location,
            is_social_action=is_social_action,
        )

    if soulfray_reveal is not None:
        # The caster's own backlash, after the action's wheels, through the same Interaction.
        from world.magic.services.soulfray import deliver_soulfray_reveal  # noqa: PLC0415

        deliver_soulfray_reveal(initiator_character, soulfray_reveal, interaction=interaction)


def _soulfray_reveal_of(result: EnhancedSceneActionResult) -> SoulfrayReveal | None:
    """The Soulfray wheel a technique-enhanced action held back for ordering (#4089)."""
    technique_result = result.technique_result
    if technique_result is None or technique_result.soulfray_result is None:
        return None
    return technique_result.soulfray_result.reveal


def _record_template_consequence_outcomes(
    *,
    action_request: SceneActionRequest,
    resolution: PendingActionResolution,
    interaction: Interaction,
) -> None:
    """Persist each rolled step of the resolved action against its row.

    A step is recorded under the sheet that rolled it: the initiator's, or for a resisted
    step the resister's (``StepResult.roller_sheet_id``). The caller sends the telnet
    readers of the row each roll's line afterwards (``tell_recorded_rolls_to_non_web``).
    """
    if action_request.action_template_id is None:
        return

    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.checks.models import Consequence  # noqa: PLC0415
    from world.checks.services import record_consequence_outcome  # noqa: PLC0415
    from world.checks.types import ModifierBreakdown  # noqa: PLC0415

    steps = [*resolution.gate_results]
    if resolution.main_result is not None:
        steps.append(resolution.main_result)
    for step in steps:
        check_result = step.rolled_check_result or step.check_result
        pool = (
            ConsequencePool.objects.filter(pk=step.consequence_pool_id).first()
            if step.consequence_pool_id is not None
            else None
        )
        consequence = (
            Consequence.objects.filter(pk=step.consequence_id).first()
            if step.consequence_id is not None
            else None
        )
        roller_sheet = (
            CharacterSheet.objects.get(pk=step.roller_sheet_id)
            if step.roller_sheet_id is not None
            else action_request.initiator_persona.character_sheet
        )
        record_consequence_outcome(
            character_sheet=roller_sheet,
            check_type=check_result.check_type,
            pool=pool,
            selected_consequence=consequence,
            breakdown=step.check_result.breakdown or ModifierBreakdown(),
            action_interaction=interaction,
            summary=interaction.content,
            check_result=check_result,
        )


def _create_result_interaction(
    *,
    action_request: SceneActionRequest,
    result: EnhancedSceneActionResult,
    target_persona: Persona | None = None,
    fury_committed: FuryTier | None = None,
) -> Interaction | None:
    """Create an interaction recording the result of a scene action.

    Args:
        action_request: The resolved SceneActionRequest.
        result: The resolution outcome (including optional technique result).
        target_persona: Override the target persona for the interaction. When
            None, falls back to ``action_request.target_persona`` (the primary
            target). Pass explicitly when resolving an additional target so the
            interaction names the correct persona rather than the primary one.
        fury_committed: Realized FuryTier post-resolution; recorded for audit.

    The returned row (and the MUTTER fragment row, when delivery is MUTTER) is
    delivered live on commit (#3807) via ``deliver_outcome_interaction``.
    """
    main_result = result.action_resolution.main_result
    check_result = main_result.check_result if main_result is not None else None
    outcome_name = check_result.outcome_name if check_result is not None else "Unknown"

    effective_target = target_persona or action_request.target_persona

    if effective_target is None:
        # Area action (e.g. a telling to the room): no target, optional pose
        # text echoed above the outcome.
        content = _area_outcome_content(
            action_request=action_request,
            outcome_name=outcome_name,
        )
        receivers: list[Persona] = []
        target_personas: list[Persona] = []
    else:
        content = _targeted_outcome_content(
            action_request=action_request,
            result=result,
            target_name=effective_target.name,
            outcome_name=outcome_name,
        )
        receivers = [effective_target]
        target_personas = [effective_target]

    mode, place, interaction_receivers = _route_delivery(action_request, receivers)

    interaction = create_interaction(
        persona=action_request.initiator_persona,
        content=content,
        mode=mode,
        scene=action_request.scene,
        place=place,
        receivers=interaction_receivers,
        fury_committed=fury_committed,
    )
    if target_personas:
        # ADR-0293 decision 3, same routing as the treatment outcome above: a
        # machine-rendered record of a resolved action request, whose target the
        # request already validated. TABLE_TALK routes this row to a Place whose
        # presence set is resolved at RESOLUTION time, so the validated kwarg would
        # refuse (and 500 an unhandled `UnreachableError` out of the REST resolver)
        # for a target who simply stood up from the table mid-action.
        write_target_personas(interaction, target_personas)

    _record_template_consequence_outcomes(
        action_request=action_request,
        resolution=result.action_resolution,
        interaction=interaction,
    )

    # #3807: this row was persisted and delivered to nobody live. Deliver on commit,
    # after the target rows above so the involvement mark has target_persona_ids.
    initiator_location = action_request.initiator_persona.character_sheet.character.location
    # #5373: telnet reads each recorded roll's line ahead of the narration; the web gets
    # the same rolls as check_lines.
    tell_recorded_rolls_to_non_web(interaction, location=initiator_location)
    deliver_outcome_interaction(interaction, location=initiator_location)

    # #3807 Part B: the roulette wheel for the roller (and the effective target,
    # when there is one — no target means an area action, roller only).
    _schedule_check_outcome_theater(
        action_request=action_request,
        check_result=check_result,
        initiator_character=action_request.initiator_persona.character_sheet.character,
        target_character=(
            effective_target.character_sheet.character if effective_target is not None else None
        ),
        interaction=interaction,
        resolution=result.action_resolution,
        soulfray_reveal=_soulfray_reveal_of(result),
    )

    if mode == InteractionMode.MUTTER:
        # #905: the room heard a fragment — and the fragment is public
        # BECAUSE it is what the room heard (#900 invariant).
        from world.scenes.interaction_services import mutter_fragment  # noqa: PLC0415

        fragment_interaction = create_interaction(
            persona=action_request.initiator_persona,
            content=mutter_fragment(content),
            mode=InteractionMode.MUTTER,
            scene=action_request.scene,
        )
        deliver_outcome_interaction(fragment_interaction, location=initiator_location)
    return interaction


def create_and_resolve_area_action(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    action_template: ActionTemplate,
    action_key: str,
    pose_text: str = "",
    effort_level: str = "medium",
    difficulty_choice: str = DifficultyChoice.NORMAL,
    spread_deed_target: object | None = None,
    extra_modifiers: int = 0,
) -> EnhancedSceneActionResult:
    """Create and immediately resolve an area (to-the-room) scene action.

    Area actions have no target and no consent round-trip — the telling resolves
    on the spot. Charges the template's action points + social fatigue (scaled by
    effort), resolves the check, echoes the pose + the outcome, and runs any
    registered resolver (e.g. spread_a_tale).

    Effort and ``extra_modifiers`` (a caller-supplied roller bonus, e.g. a chosen
    specialization) are applied as check modifiers, not difficulty deltas.
    Effort is threaded via ``start_action_resolution``'s own ``effort_level``
    parameter (#3066), not pre-folded here — perform_check applies
    ``EFFORT_CHECK_MODIFIER`` internally exactly once and awards check-based
    development points (#3039) for it.

    Raises:
        ValidationError: if the initiator lacks the template's action-point cost.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.fatigue.services import apply_fatigue  # noqa: PLC0415

    character = initiator_persona.character_sheet.character

    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.scenes.level_services import scene_level  # noqa: PLC0415

    word = difficulty_choice if difficulty_choice in DifficultyChoice.values else None
    difficulty = gm_word_difficulty(word or DifficultyChoice.NORMAL, scene_level(scene))

    with transaction.atomic():
        # AP spend lives INSIDE the atomic (as a savepoint) so a failed
        # resolution rolls the debit back — never charge for a spread that
        # didn't happen.
        ap_pool = ActionPointPool.get_or_create_for_character(character)
        if action_template.ap_cost and not ap_pool.spend(action_template.ap_cost):
            msg = f"Not enough action points (need {action_template.ap_cost})."
            raise ValidationError(msg)

        request = SceneActionRequest.objects.create(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=None,
            action_template=action_template,
            action_key=action_key,
            pose_text=pose_text,
            effort_level=effort_level,
            difficulty_choice=difficulty_choice,
            spread_deed_target=spread_deed_target,
            status=ActionRequestStatus.PENDING,
        )
        context = ResolutionContext(character=character, target=None)
        action_resolution = start_action_resolution(
            character=character,
            template=action_template,
            target_difficulty=difficulty,
            context=context,
            extra_modifiers=extra_modifiers,
            effort_level=effort_level,
        )
        result = EnhancedSceneActionResult(
            action_resolution=action_resolution, action_key=action_key
        )

        request.status = ActionRequestStatus.RESOLVED
        request.resolved_at = timezone.now()
        request.resolved_difficulty = difficulty
        request.save(update_fields=["status", "resolved_at", "resolved_difficulty"])

        apply_fatigue(
            initiator_persona.character_sheet,
            ActionCategory.SOCIAL,
            action_template.social_fatigue_cost,
            effort_level,
        )

        result_interaction = _create_result_interaction(action_request=request, result=result)
        if result_interaction is not None:
            request.result_interaction = result_interaction.stored
            request.save(update_fields=["result_interaction"])

        resolver = get_resolver(action_key)
        if resolver is not None:
            resolver(request, result)

    return result


register_custom_action_resolver("treat_condition", _resolve_treatment_request)
