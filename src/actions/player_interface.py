"""Unified player action availability and dispatch — merges challenge, combat, and registry.

``get_player_actions`` is the single read path for the action picker UI.  It is
recomputed on every call (no caching) so that GM-spawned challenges and encounter
state changes appear immediately on the next request.

``dispatch_player_action`` is the single write path.  It validates the incoming
``ActionRef`` against the character's *current* availability (security + stale-ref
recovery), then either:
- defers the action as a round declaration (when a DECLARING round is active), or
- dispatches immediately to the appropriate backend resolver.

Backend resolution:
- CHALLENGE  -- delegates to ``world.mechanics.services.get_available_actions``; adapts
  each ``AvailableAction`` (which already carries resolved ``resolved_check_type`` and
  ``resolved_action_template`` instances populated by the prefetch chain) into a
  ``PlayerAction``.
- WORLD_INTERACTION (#2503) -- the SAME ``get_available_actions`` call also surfaces
  bare-object affordances: an ``AvailableAction`` with ``challenge_instance_id=None``
  and ``target_object``/``resolved_default_template`` set instead (synthesized from an
  ``Application.default_template`` match against an ``ObjectProperty``, no authored
  ``ChallengeInstance`` yet). ``_avail_to_player_action`` branches on
  ``challenge_instance_id is None`` to build a WORLD_INTERACTION ``ActionRef``
  (``application_id`` + ``target_object_id``) instead of a CHALLENGE one.
  ``dispatch_player_action`` mints the instance via ``instantiate_challenge`` at
  dispatch time, then resolves through the unchanged ``resolve_challenge`` path --
  see ``_dispatch_world_interaction``. No round-declaration gating (dispatched
  immediately, like REGISTRY): object interaction isn't a combat/social-round
  concern.
- COMBAT      -- only when ``get_active_round_context`` returns a ``RoundContext``
  whose ``is_declaration_open`` is ``True``; enumerates the character's known
  techniques that have an ``action_template`` (= combat-usable techniques) and
  emits one ``PlayerAction`` per technique.  Also emits clash-contribution
  ``PlayerAction``s for each ``ACTIVE`` clash in the participant's encounter: one
  ``FOCUSED`` slot and one ``PASSIVE`` slot per clash, per the design spec (§4 —
  every PC in the encounter sees every active clash; POV-filter is post-positioning).
- REGISTRY    -- ``get_actions_for_target_type`` returns registry ``Action`` singletons;
  these have no ``ActionTemplate`` / ``check_type`` so by default registry actions are
  excluded from ``get_player_actions``.  ``dispatch_player_action`` still handles REGISTRY
  refs for immediate execution (no declaration gating needed for utility actions).

Registry exclusion note:
  Every registry ``Action`` in ``actions.registry`` is a pure Python singleton with no
  database model and no associated ``ActionTemplate``.  The ``PlayerAction`` descriptor
  requires a resolved ``CheckType`` instance (the unifying resolution anchor), which
  cannot be provided for registry actions until they are backed by ``ActionTemplate``
  rows.  They are excluded rather than emitted with a placeholder to avoid confusing the
  dispatch layer -- UNLESS a small per-action adapter hand-builds the ``PlayerAction``
  itself with ``check_type=None``, the pattern ``_positioning_actions``/
  ``_set_the_stage_actions``/``_battle_staging_actions`` use for REGISTRY actions that
  need web-panel visibility but aren't (and don't want to become) ActionTemplate-backed.

  ``identify`` (``actions/definitions/identification.py``) deliberately does NOT get one
  of these adapters (#1107 Task 3 review, Critical finding): every generic-panel consumer
  of ``get_player_actions`` (``ActionPanel.tsx``, ``PersonaContextMenu.tsx``) dispatches
  its listed entries through ``createActionRequest`` -- the CONSENT pipeline
  (``world.scenes.action_services.create_action_request`` /
  ``_resolve_accepted_action_request``). Identify is a no-consent private perception roll
  (ADR-0024 -- it doesn't act on the target's behavior) with no ``ActionTemplate`` and no
  ``CUSTOM_ACTION_RESOLVERS`` entry, so a consent-pipeline dispatch would both hand the
  masked target a veto it shouldn't have and crash on accept (``ValueError`` in
  ``_resolve_standard_action``, no template/resolver to resolve against). Its only
  correct web path is direct REGISTRY REST dispatch (``useDispatchPlayerAction`` ->
  ``_dispatch_registry`` -> ``.run()``) from a dedicated ``PersonaContextMenu`` "Identify"
  item (mirroring that menu's pre-existing ``challenge`` dispatch), never from a listing a
  generic panel would render+fire through ``createActionRequest``.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, NamedTuple

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from actions.constants import ActionBackend, ActionCategory, TargetKind
from actions.errors import ActionDispatchError
from actions.registry import get_action
from actions.round_context import RoundContext, get_active_round_context
from actions.types import (
    ActionRef,
    ActionResult,
    CastPreview,
    DispatchResult,
    FuryResonanceOption,
    FuryResonanceTierIntensity,
    FuryTierOption,
    PlayerAction,
    StrainAvailability,
    TargetFilters,
    TargetSpec,
    TargetType,
)
from world.areas.positioning.constants import CreatureTraversal
from world.checks.text import card_text, head_label
from world.magic.models import CharacterTechnique, FuryTier
from world.magic.specialization.services import ALT_RESONANCE_UNSET, SHEET_UNSET
from world.mechanics.services import attach_check_cards, get_available_actions

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.base import Action
    from actions.models import ActionTemplate
    from world.areas.positioning.models import Position
    from world.character_sheets.models import CharacterSheet
    from world.combat.types import PassOption
    from world.conditions.models import ConditionTemplate
    from world.consent.models import SocialConsentCategory
    from world.magic.models import CharacterAnima, Resonance, Technique
    from world.magic.types.kindling import KindledResonance
    from world.magic.types.techniques import CastResonanceOption
    from world.mechanics.types import AvailableAction
    from world.scenes.action_availability import AvailableEnhancement


# Sentinel for "caller did not supply a round context" — distinguishes from None (no active round).
# Used as the default value for the optional ``ctx`` parameter on _combat_actions and
# _clash_contribution_actions so that passing ``ctx=None`` (no active round, already resolved)
# and passing nothing (not yet resolved) are distinguishable.
_UNSET = object()


# Action kwargs only server code may set (see ``dispatch_player_action``).
SERVER_SUPPLIED_KWARGS = frozenset({"account"})

_TELNET_CONFIRM_LINE = "Send the command again to go ahead."


def _route_world_interaction(
    character: ObjectDB,
    sheet: CharacterSheet | None,
    ref: ActionRef,
    ctx: RoundContext | None,
) -> DispatchResult:
    """Route a WORLD_INTERACTION ref (#2503): mint + resolve immediately.

    In a fight with the declaration window open it is the round's declared action
    instead (#4154): a combatant must not act outside the round.
    """
    _refuse_closed_combat_round(ctx)
    if _is_open_combat_declaration(ctx):
        return _declare_world_interaction(character, sheet, ref, ctx)  # type: ignore[arg-type] — a combat ctx exists only when a sheet resolved
    return _dispatch_world_interaction(character, ref, ctx)


def dispatch_player_action(
    character: ObjectDB,
    ref: ActionRef,
    kwargs: dict[str, Any],
    *,
    from_telnet: bool = False,
) -> DispatchResult:
    """Route a chosen action to the correct backend, declaration-gated when a round is active.

    Validates the incoming ``ref`` against the character's *current* availability —
    not trusting client-supplied ids directly.  This is both the stale/forged-ref
    safety property and the mechanism for recovering the resolved model instances
    needed by each backend.

    Args:
        character: The character's ``ObjectDB`` instance performing the action.
        ref: The typed dispatch reference echoed from the client.
        kwargs: Backend-specific dispatch parameters (e.g. ``effort_level`` for COMBAT).
        from_telnet: True when a telnet command (``DispatchCommand``) made the call. A
            CHALLENGE approach whose check card can kill is then shown first and rolls on
            the second send (see ``_telnet_challenge_confirmation``); the web does not
            pass it and rolls at once.

    Returns:
        A ``DispatchResult`` indicating whether the action was deferred (round
        declaration) or executed immediately, plus any immediate result detail.

    Raises:
        ActionDispatchError: With ``UNKNOWN_ACTION_REF`` if the ref does not match
            any currently-available action for this character.
        ActionDispatchError: With ``ROUND_DECLARATION_CLOSED`` if a round is active
            but the declaration window has already closed (propagated from
            ``record_declaration``).
    """
    # Server-supplied kwargs never come from the client: an account-authorized action
    # (``actor=None, account=<request account>``) trusts ``account`` because its own
    # view or command set it. Dispatch kwargs are client data (websocket ``execute_action``
    # and REST dispatch pass them through), so a forged ``account`` is dropped here and an
    # action that falls back to the actor's own account sees none (#3299).
    kwargs = {key: value for key, value in kwargs.items() if key not in SERVER_SUPPLIED_KWARGS}
    sheet = _get_character_sheet(character)

    # Step 1: get the active round context (None if not in an active round).
    # We pass the sheet; fall back gracefully if no sheet (REGISTRY still works).
    ctx = get_active_round_context(sheet) if sheet is not None else None

    # REGISTRY: validate the key exists; no round gating — always immediate.
    if ref.backend == ActionBackend.REGISTRY:
        return _dispatch_registry(character, ref, kwargs, ctx)

    if ref.backend == ActionBackend.WORLD_INTERACTION:
        return _route_world_interaction(character, sheet, ref, ctx)

    # SCENE_ADAPTIVE: anti-spam gated, then immediate or declaration-deferred.
    if ref.backend == ActionBackend.SCENE_ADAPTIVE:
        return _dispatch_scene_adaptive(character, ref, kwargs, ctx)

    # Step 2: recover authoritative resolution inputs (validates ref against current availability).
    if ref.backend == ActionBackend.CHALLENGE:
        _refuse_closed_combat_round(ctx)
        avail = _find_available_action_for_ref(character, ref)
        if from_telnet:
            # The confirmation reads the card, so it is built for this one match.
            attach_check_cards(character, [avail], character.db_location)
            confirmation = _telnet_challenge_confirmation(sheet, avail)
            if confirmation is not None:
                return confirmation
        player_action = _avail_to_player_action(avail)

    else:
        # COMBAT: only surfaced during a DECLARING round; no round = invalid ref.
        if ctx is None or not ctx.is_declaration_open:
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

        player_action = _recover_combat_player_action(character, ref)
        avail = None  # COMBAT doesn't use AvailableAction

        # Clash-contribution path: bypass record_declaration and write directly.
        # ClashContributionDeclaration does not produce a CombatRoundAction row —
        # it is consumed by _resolve_clashes in the post-pass after all round actions
        # are resolved.  technique_id is required: ClashContributionDeclaration.technique
        # is non-nullable (world/combat/models.py, on_delete=PROTECT, no null=True).
        if ref.clash_id is not None:
            return _dispatch_clash_contribution(ctx, ref, kwargs)

    # Step 3: route — declaration-gated or immediate.
    declaration_open = ctx is not None and ctx.is_declaration_open
    if declaration_open:
        # Declaration window is open — defer to round resolution.
        ctx.record_declaration(sheet, player_action, kwargs)  # type: ignore[arg-type] — sheet is non-None: ctx only exists when a sheet resolved
        # Attempt presence-gated resolution: once every present ACTIVE participant has
        # declared, the social round resolves automatically.
        _maybe_resolve_scene_round(ctx)
        _maybe_resolve_combat_round_on_ready(ctx)
        return DispatchResult(backend=ref.backend, deferred=True)

    return _dispatch_immediate_challenge(character, avail, ctx)


def _telnet_challenge_confirmation(
    sheet: CharacterSheet | None,
    avail: AvailableAction,
) -> DispatchResult | None:
    """The first telnet send of a challenge approach that can kill: show the card, roll nothing.

    Returns None when the send goes ahead: the card has no can-kill mark, or this approach on
    this challenge was already shown to the character and is now sent again (the waiting
    confirmation is removed). Otherwise registers the confirmation, replacing whatever the
    character had waiting, and returns the card line with the instruction to send again.
    """
    from commands.pending_actions import (  # noqa: PLC0415
        PendingChallenge,
        pop_pending_challenge,
        register_pending,
    )

    card = avail.check_card
    instance_id = avail.challenge_instance_id
    approach_id = avail.approach_id
    if sheet is None or card is None or not card.can_kill:
        return None
    if instance_id is None or approach_id is None:
        return None
    if pop_pending_challenge(sheet.pk, instance_id, approach_id):
        return None
    register_pending(sheet.pk, PendingChallenge(instance_id, approach_id))
    message = f"{card_text(card, title=avail.challenge_name)}\n{_TELNET_CONFIRM_LINE}"
    return DispatchResult(
        backend=ActionBackend.CHALLENGE,
        deferred=False,
        detail=ActionResult(success=False, message=message),
    )


def _dispatch_registry(
    character: ObjectDB,
    ref: ActionRef,
    kwargs: dict[str, Any],
    ctx: RoundContext | None = None,
) -> DispatchResult:
    """Resolve and run a REGISTRY action immediately (no round gating).

    A turn-costing REGISTRY action (``costs_turn``) still drives an active scene round
    after it runs — a social round resolves if its present set is complete; a danger
    round ticks immediately.
    """
    action_obj = get_action(ref.registry_key or "")
    if action_obj is None:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)
    # Merge non-ObjectDB target ids from the ref into kwargs so REGISTRY actions
    # that operate on non-ObjectDB models (e.g. move_to_position, set_the_stage) receive them.
    merged_kwargs = dict(kwargs)
    if ref.position_id is not None:
        merged_kwargs["position_id"] = ref.position_id
    if ref.blueprint_id is not None:
        merged_kwargs["blueprint_id"] = ref.blueprint_id
    if ref.feature_id is not None:
        merged_kwargs["feature_id"] = ref.feature_id
    # A ref's approach_id overrides kwargs["approach_id"]; only stunt refs set it
    # (pass refs carry the approach in kwargs).
    if ref.approach_id is not None:
        merged_kwargs["approach_id"] = ref.approach_id
    result = action_obj.run(actor=character, **merged_kwargs)
    _drive_scene_round_for_turn_cost(action_obj, ctx)
    return DispatchResult(backend=ActionBackend.REGISTRY, deferred=False, detail=result)


def _scene_adaptive_target(kwargs: dict[str, Any]) -> Any:
    """Resolve ``target_persona_id`` from *kwargs* into a ``Persona`` instance, or ``None``."""
    target_persona_id = kwargs.get("target_persona_id")
    if target_persona_id is None:
        return None
    from world.scenes.models import Persona  # noqa: PLC0415

    try:
        return Persona.objects.get(pk=target_persona_id)
    except Persona.DoesNotExist:
        return None


def _dispatch_scene_adaptive(
    character: ObjectDB,
    ref: ActionRef,
    kwargs: dict[str, Any],
    ctx: RoundContext | None,
) -> DispatchResult:
    """Resolve and run a SCENE_ADAPTIVE action: anti-spam gated, then immediate or deferred.

    Flow:
    1. Anti-spam check — reject if the sheet acted too recently.
    2. Look up the action in the registry.
    3. If a round context is active:
       a. Ask the action for a round declaration; if one is returned and the window is open,
          record it and return deferred=True.
       b. Otherwise check is_repeat_blocked; raise ROUND_REPEAT_BLOCKED if blocked.
    4. Run immediately, mark acted, feed the pose-order ledger.
    """
    from commands.pending_actions import check_anti_spam, mark_acted  # noqa: PLC0415
    from world.scenes.models import get_scene_round_defaults_config  # noqa: PLC0415

    sheet = _get_character_sheet(character)
    if sheet is not None:
        cooldown = check_anti_spam(sheet.pk, get_scene_round_defaults_config().anti_spam_seconds)
        if cooldown is not None:
            raise ActionDispatchError(ActionDispatchError.ANTI_SPAM_COOLDOWN)

    action_obj = get_action(ref.registry_key or "")
    if action_obj is None:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    target_persona = _scene_adaptive_target(kwargs)
    run_kwargs = dict(kwargs)
    if ref.technique_id is not None:
        run_kwargs.setdefault("technique_id", ref.technique_id)

    if ctx is not None:
        decl = action_obj.round_declaration(ctx, **run_kwargs)
        if isinstance(decl, ActionResult):
            # Soulfray gate (or similar short-circuit): the action registered a pending
            # cast and returned a prompt message.  Do NOT record a declaration or run
            # execute() — return the message as a non-deferred result.
            return DispatchResult(backend=ActionBackend.SCENE_ADAPTIVE, deferred=False, detail=decl)
        if ctx.is_declaration_open and decl is not None:
            player_action, decl_kwargs = decl
            ctx.record_declaration(sheet, player_action, decl_kwargs)  # type: ignore[arg-type]
            return DispatchResult(backend=ActionBackend.SCENE_ADAPTIVE, deferred=True, detail=None)
        if ctx.is_repeat_blocked(sheet, ref, target_persona):
            raise ActionDispatchError(ActionDispatchError.ROUND_REPEAT_BLOCKED)

    result = action_obj.run(actor=character, **run_kwargs)
    if result.success:
        _record_scene_adaptive_acted(sheet, ctx, ref, target_persona, mark_acted)
    return DispatchResult(backend=ActionBackend.SCENE_ADAPTIVE, deferred=False, detail=result)


def _record_scene_adaptive_acted(
    sheet: Any,
    ctx: RoundContext | None,
    ref: ActionRef,
    target_persona: Any,
    mark_acted: Any,
) -> None:
    """Record anti-spam and pose-order side-effects after a successful SCENE_ADAPTIVE action."""
    if sheet is not None:
        mark_acted(sheet.pk)
    if ctx is not None and sheet is not None:
        ctx.record_immediate_action(sheet, ref, target_persona)


def _recover_combat_player_action(character: ObjectDB, ref: ActionRef) -> PlayerAction:
    """Recover the COMBAT ``PlayerAction`` for *ref*, carrying any client slot intent.

    The availability layer rebuilds the ref with technique_id only; carry the
    client's slot intent (focused vs passive-<category>) onto it so the
    declaration routes to the correct CombatRoundAction slot (#874).
    """
    player_action = _find_combat_player_action_for_ref(character, ref)
    if ref.action_slot is not None:
        player_action = dataclasses.replace(
            player_action,
            ref=dataclasses.replace(player_action.ref, action_slot=ref.action_slot),
        )
    return player_action


def _dispatch_immediate_challenge(
    character: ObjectDB,
    avail: AvailableAction | None,
    ctx: RoundContext | None,
) -> DispatchResult:
    """Resolve a CHALLENGE action immediately and tick the scene round if active.

    ``avail`` is guaranteed non-None on the live path: COMBAT without a round
    context raised earlier; CHALLENGE always sets ``avail``; REGISTRY returned early.
    """
    if avail is None:  # defensive: should be unreachable
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    # Deferred import: challenge_resolution imports actions.services; top-level would cycle.
    from world.mechanics.challenge_resolution import resolve_challenge  # noqa: PLC0415

    resolution = resolve_challenge(
        character,
        avail.resolved_challenge_instance,  # type: ignore[arg-type]
        avail.resolved_challenge_approach,  # type: ignore[arg-type]
        avail.capability_source,
    )

    # Post-dispatch tick: a CHALLENGE action costs a turn; advance the scene round if active.
    _tick_scene_round_if_active(ctx)

    return DispatchResult(backend=ActionBackend.CHALLENGE, deferred=False, detail=resolution)


def _dispatch_world_interaction(
    character: ObjectDB,
    ref: ActionRef,
    ctx: RoundContext | None,
) -> DispatchResult:
    """Mint a ChallengeInstance for a bare-object affordance ref, then resolve it (#2503).

    Re-validates ``ref`` against the character's *current* availability by
    recomputing ``get_available_actions`` and matching ``(application_id,
    target_object_id)`` — the same stale/forged-ref safety property
    ``_find_available_action_for_ref`` provides for CHALLENGE, applied to the
    pair that identifies a bare-object affordance before any instance exists.
    An object that left the room, lost its property, or a capability the
    character no longer has all surface here as a clean
    ``ActionDispatchError(UNKNOWN_ACTION_REF)`` — no instance is minted.

    Once matched, mints via ``instantiate_challenge(resolved_default_template,
    location, target_object)`` and resolves through the EXACT same
    ``resolve_challenge`` used by the CHALLENGE backend — zero reimplementation.
    """
    avail = _find_available_action_for_world_interaction_ref(character, ref)

    location = character.db_location
    template = avail.resolved_default_template
    target_object = avail.target_object
    approach = avail.resolved_challenge_approach
    if location is None or template is None or target_object is None or approach is None:
        # Defensive: should be unreachable — a matched bare-object AvailableAction
        # always carries all four (see AvailableAction's #2503 docstring).
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    # Deferred import: challenge_resolution imports actions.services; top-level would cycle.
    from world.mechanics.challenge_resolution import (  # noqa: PLC0415
        instantiate_challenge,
        resolve_challenge,
    )

    instance = instantiate_challenge(template, location=location, target_object=target_object)
    resolution = resolve_challenge(
        character,
        instance,
        approach,
        avail.capability_source,
    )

    # Post-dispatch tick: a WORLD_INTERACTION action costs a turn; advance the scene
    # round if active (mirrors _dispatch_immediate_challenge's tail).
    _tick_scene_round_if_active(ctx)

    return DispatchResult(
        backend=ActionBackend.WORLD_INTERACTION,
        deferred=False,
        detail=resolution,
    )


def _refuse_closed_combat_round(ctx: RoundContext | None) -> None:
    """Refuse an object action from a fighter while the round is not taking declarations.

    In a fight an object action is the round's declared action (#4154); while the round
    resolves or waits between rounds it is neither declared nor resolved on the spot, so a
    combatant never acts outside the round.

    Raises:
        ActionDispatchError: ``ROUND_DECLARATION_CLOSED`` for a combat round not DECLARING.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

    if isinstance(ctx, CombatRoundContext) and not ctx.is_declaration_open:
        raise ActionDispatchError(ActionDispatchError.ROUND_DECLARATION_CLOSED)


def _is_open_combat_declaration(ctx: RoundContext | None) -> bool:
    """True when *ctx* is a combat round whose declaration window is open."""
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

    return isinstance(ctx, CombatRoundContext) and ctx.is_declaration_open


def _declare_world_interaction(
    character: ObjectDB,
    sheet: CharacterSheet,
    ref: ActionRef,
    ctx: RoundContext,
) -> DispatchResult:
    """Declare a bare-object attempt as the character's action for the round (#4154).

    Validates *ref* against current availability (the position gate included), then
    gets or mints the challenge for the object: an active instance of the same template at
    the same place and object is reused (a second setter joins the first's), otherwise
    one is minted. The attempt is recorded as an ordinary challenge declaration, so the
    round's post-pass rolls it in initiative order and revalidates it like any other.
    Returns deferred: nothing happens until the round resolves.
    """
    # Deferred import: challenge_resolution imports actions.services; top-level would cycle.
    from world.mechanics.challenge_resolution import instantiate_challenge  # noqa: PLC0415
    from world.mechanics.models import ChallengeInstance  # noqa: PLC0415

    avail = _find_available_action_for_world_interaction_ref(character, ref, allow_minted=True)
    with transaction.atomic():
        if avail.challenge_instance_id is None:
            location = character.db_location
            template = avail.resolved_default_template
            target_object = avail.target_object
            if location is None or template is None or target_object is None:
                # Defensive: a bare-object AvailableAction always carries all three.
                raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)
            instance = ChallengeInstance.objects.filter(
                template=template, location=location, target_object=target_object, is_active=True
            ).first() or instantiate_challenge(
                template, location=location, target_object=target_object
            )
            avail = dataclasses.replace(
                avail,
                challenge_instance_id=instance.pk,
                approach_id=avail.resolved_challenge_approach.pk,  # type: ignore[union-attr]
                resolved_challenge_instance=instance,
            )
        ctx.record_declaration(sheet, _avail_to_player_action(avail), {})
    _maybe_resolve_combat_round_on_ready(ctx)
    return DispatchResult(backend=ActionBackend.WORLD_INTERACTION, deferred=True)


def _find_available_action_for_world_interaction_ref(
    character: ObjectDB, ref: ActionRef, *, allow_minted: bool = False
) -> AvailableAction:
    """Find the synthesized bare-object ``AvailableAction`` matching *ref* (#2503).

    Recomputes the character's reachable actions fresh (no caching) and matches on
    ``(application_id, target_object_id)`` — the two ids stable before any
    ``ChallengeInstance`` exists. Only matches synthesized entries
    (``challenge_instance_id is None``); an authored CHALLENGE action can never
    satisfy a WORLD_INTERACTION ref, unless ``allow_minted`` is set (#4154): a
    declaration in a fight also matches the challenge an earlier attempt minted for the
    same application and object, so a second setter holding the same ref still finds it.

    Raises:
        ActionDispatchError: With ``UNKNOWN_ACTION_REF`` if no match found.
    """
    location = character.db_location
    if location is None:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    for avail in reachable_available_actions(character, location):
        if avail.application_id != ref.application_id:
            continue
        if avail.challenge_instance_id is None:
            target = avail.target_object
        elif allow_minted and avail.resolved_challenge_instance is not None:
            target = avail.resolved_challenge_instance.target_object
        else:
            continue
        # A greyed-out entry (unmet prerequisites) is shown, never dispatchable (#4154).
        if target is not None and target.pk == ref.target_object_id and avail.prerequisite_met:
            return avail

    raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)


def reachable_available_actions(
    character: ObjectDB,
    location: ObjectDB,  # noqa: OBJECTDB_PARAM - a room, whatever its typeclass
    *,
    with_cards: bool = False,
) -> list[AvailableAction]:
    """The actions *character* can take at *location*, with the fight rules applied (#4154).

    Outside a fight this is ``get_available_actions``. In a fight it is
    ``fight_available_actions``: a technique's capability is used by casting it, never
    through an object action, and an object out of reach is not offered. Every read of
    availability a player acts on goes through here (the action list, the target menu and
    the dispatch checks), so a forged ref for an object across the room is refused like one
    that was never offered.
    """
    sheet = _get_character_sheet(character)
    if sheet is not None:
        from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415
        from world.combat.services.detonation import fight_available_actions  # noqa: PLC0415

        combat_ctx = resolve_combat_round_context(sheet)
        if combat_ctx is not None:
            actions = fight_available_actions(combat_ctx.participant, location)
            if with_cards:
                attach_check_cards(character, actions, location)
            return actions
    return get_available_actions(character, location, with_cards=with_cards)


def _tick_scene_round_if_active(ctx: RoundContext | None) -> None:
    """Advance the scene round (tick DoTs) if *ctx* is a ``SceneRoundContext``.

    Called after an immediate CHALLENGE resolution. COMBAT cannot occur inside a scene round
    (``get_active_round_context`` returns combat context first), so only CHALLENGE reaches the
    immediate-resolution path while a scene round is active.
    """
    from world.scenes.round_context import SceneRoundContext  # noqa: PLC0415

    if isinstance(ctx, SceneRoundContext):
        from world.scenes.round_services import advance_scene_round_for_action  # noqa: PLC0415

        advance_scene_round_for_action(ctx.scene_round)


def _drive_scene_round_for_turn_cost(action_obj: Action, ctx: RoundContext | None) -> None:
    """Drive an active scene round after a turn-costing REGISTRY action.

    No-op unless *action_obj* is turn-costing and a scene round is active. STRICT
    (declaration-open) rounds — including danger rounds, which are STRICT —
    gather-and-resolve via presence-gated resolution; OPEN/POSE_ORDER rounds tick
    immediately."""
    if not action_obj.costs_turn or ctx is None:
        return
    if ctx.is_declaration_open:
        _maybe_resolve_scene_round(ctx)
    else:
        _tick_scene_round_if_active(ctx)


def _maybe_resolve_scene_round(ctx: RoundContext | None) -> None:
    """Resolve an active scene round if the presence-gated completion rule is met.

    Called after a turn-costing declaration/action. No-op for combat contexts and for
    OPEN/POSE_ORDER rounds (which tick immediately via ``_tick_scene_round_if_active``).
    A danger round is STRICT, so it resolves here — and ``resolve_scene_round`` owns the
    danger auto-end once the peril clears."""
    from world.scenes.round_context import SceneRoundContext  # noqa: PLC0415

    if isinstance(ctx, SceneRoundContext):
        from world.scenes.round_services import maybe_resolve_scene_round  # noqa: PLC0415

        maybe_resolve_scene_round(ctx.scene_round)


def _maybe_resolve_combat_round_on_ready(ctx: RoundContext | None) -> None:
    """Resolve a READY-pace fight now if this object action was the last to be ready (#4154).

    A declared object action (a set-off) counts as ready, so the setter may be the last
    participant the round waits on; this runs the same check ``ReadyAction`` does.
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

    if isinstance(ctx, CombatRoundContext):
        from world.combat.services.encounter.readiness import (  # noqa: PLC0415
            maybe_resolve_on_ready,
        )

        maybe_resolve_on_ready(ctx.participant.encounter)


def get_player_actions(character: ObjectDB, *, with_cards: bool = True) -> list[PlayerAction]:
    """Return all available ``PlayerAction`` descriptors for *character*.

    Merges the challenge, combat, and registry backends into a single homogeneous
    list.  Recomputed on every call — no caching.

    Each ``PlayerAction`` is enriched with:
    - ``enhancements``: tuple of ``AvailableEnhancement`` (techniques the
      character knows whose ``ActionEnhancement`` rows reference the action's
      key/template).
    - ``target_spec``: ``TargetSpec`` for hand-coded actions that set
      ``target_kind`` / ``target_filters`` on the class; synthesized for
      data-driven social ``ActionTemplate``-backed actions; ``None`` for
      self-actions or unknown shapes.
    - ``strain``: ``StrainAvailability`` carrying the character's anima cap
      when at least one enhancement is reachable AND the character has a
      ``CharacterAnima`` row.

    Args:
        character: The character's ``ObjectDB`` instance (the game object, not
            ``CharacterSheet``).  The character's ``db_location`` is used to look
            up active challenges.
        with_cards: Build each challenge entry's ``check_card`` and put the roll's
            difficulty word on stunt entries. A caller that only matches an entry, and
            shows none of that, passes False and reads nothing for cards.

    Returns:
        A list of ``PlayerAction`` instances sorted by backend then by their
        natural order within each backend.  Never ``None``; empty list if no
        actions are available.
    """
    actions: list[PlayerAction] = []

    # Resolve the round context once and share it across helpers that need it.
    # _combat_actions and _clash_contribution_actions both require the same lookup;
    # resolving once here halves the SceneRoundParticipant query cost.
    sheet = _get_character_sheet(character)
    ctx = get_active_round_context(sheet) if sheet is not None else None

    actions.extend(_challenge_actions(character, with_cards=with_cards))
    actions.extend(_combat_actions(character, ctx=ctx))
    actions.extend(_clash_contribution_actions(character, ctx=ctx))
    actions.extend(_scene_actions(character))
    actions.extend(_positioning_actions(character, with_cards=with_cards))
    actions.extend(_set_the_stage_actions(character))
    actions.extend(_gm_place_in_position_actions(character))
    actions.extend(_battle_staging_actions(character))
    actions.extend(_gm_attach_feature_actions(character))
    # Registry backend: all remaining registry actions excluded (no ActionTemplate /
    # check_type) — see module docstring.  When a registry action gains ActionTemplate
    # backing, or needs web-panel visibility without one, add it to an adapter above
    # (or a new one) rather than uncommenting a blanket _registry_actions(character).
    # ``identify`` is deliberately NOT listed here (#1107 Task 3 review, Critical
    # finding) — every consumer of this list dispatches through the CONSENT pipeline
    # (createActionRequest), which identify must never enter. See the module docstring's
    # "identify" paragraph. It's reached instead by a dedicated PersonaContextMenu
    # "Identify" item that dispatches REGISTRY REST directly (useDispatchPlayerAction),
    # plus telnet (CmdIdentify).

    # Single batched pass: attach enhancements/target_spec/strain to each
    # PlayerAction. All queries happen once for the whole character.
    _enrich_player_actions(character, actions)

    return actions


# ---------------------------------------------------------------------------
# Private backend adapters
# ---------------------------------------------------------------------------


def _challenge_actions(character: ObjectDB, *, with_cards: bool = False) -> list[PlayerAction]:
    """Adapt ``AvailableAction`` list from the mechanics service into ``PlayerAction``s."""
    location = character.db_location  # ObjectDB.db_location (FK)
    if location is None:
        return []

    available = reachable_available_actions(character, location, with_cards=with_cards)
    result: list[PlayerAction] = []

    for avail in available:
        if avail.resolved_check_type is None:
            # Defensive: should not happen because _match_approaches always populates
            # resolved_check_type, but skip gracefully if it ever does.
            continue
        result.append(_avail_to_player_action(avail))

    return result


def _fury_ladder() -> list[FuryTier]:
    """The authored fury ladder, shallowest first."""
    from world.magic.models import FuryTier  # noqa: PLC0415

    return list(FuryTier.objects.order_by("depth"))


def _fury_tier_options(ladder: list[FuryTier]) -> tuple[FuryTierOption, ...]:
    """The fury ladder, offered alongside every combat declaration (#4738)."""
    from world.magic.services.fury import full_trade_intensities  # noqa: PLC0415

    full = full_trade_intensities(ladder)
    return tuple(
        FuryTierOption(
            id=tier.pk,
            name=tier.name,
            depth=tier.depth,
            control_surrendered=tier.control_surrendered,
            is_berserk=tier.berserk_severity > 0,
            full_intensity=full[tier.pk],
        )
        for tier in ladder
    )


def _eligible_fury_resonances(
    sheet: CharacterSheet, ladder: list[FuryTier]
) -> tuple[FuryResonanceOption, ...]:
    """The kindled resonances she can give in to now, with their strength word (#5124).

    A resonance is offered only while it is kindled and its strength lets her give in at
    least the shallowest tier. Each carries the deepest tier depth its strength reaches and,
    per tier, the most that tier can buy at that strength: the trade at the highest authored
    degree share (#4738), so the picker does no tuning math.
    """
    from world.magic.models import KindledStrengthTier  # noqa: PLC0415
    from world.magic.services.fury import (  # noqa: PLC0415
        full_trade_intensities,
        get_fury_config,
        provocation_bonus_percent,
        provocation_cap,
        top_share_percent,
    )
    from world.magic.services.kindling import kindled_resonances_now  # noqa: PLC0415

    top_percent = top_share_percent()
    check_name = get_fury_config().get_check_trait_display()
    weakest = KindledStrengthTier.objects.order_by("rank").first()
    weakest_depth = max(
        (tier for tier in ladder if tier.depth <= provocation_cap(weakest)),
        key=lambda tier: tier.depth,
        default=None,
    )
    options: list[FuryResonanceOption] = []
    for entry in kindled_resonances_now(sheet):
        strength = entry.tier
        cap = provocation_cap(strength)
        if strength is None or cap < 1:
            continue
        full = full_trade_intensities(
            ladder, provocation_bonus_percent(strength), top_percent=top_percent
        )
        options.append(
            FuryResonanceOption(
                id=entry.resonance.pk,
                name=entry.resonance.name,
                strength_name=strength.name,
                control_check_name=check_name,
                provocation_cap=cap,
                tier_full_intensities=tuple(
                    FuryResonanceTierIntensity(tier_id=tier.pk, full_intensity=full[tier.pk])
                    for tier in ladder
                ),
                weakest_strength_name=weakest.name if weakest is not None else "",
                weakest_depth_name=weakest_depth.name if weakest_depth is not None else "",
            )
        )
    return tuple(options)


def _combat_techniques(
    sheet: CharacterSheet,
) -> tuple[dict[int, CharacterTechnique], list[Technique]]:
    """Read the character's combat holds and include any readied combat ultimate."""
    from world.magic.services.ultimates import readied_ultimate  # noqa: PLC0415

    # Enumerate techniques the character knows that have an action_template.
    # select_related ensures no per-technique queries for action_template + check_type.
    grants = CharacterTechnique.objects.filter(
        character=sheet,
        technique__action_template__isnull=False,
    ).select_related(
        "technique",
        "technique__action_template",
        "technique__action_template__check_type",
    )

    # The readied Audere ultimate (if any) joins the known-technique list for
    # this one declaration window -- it never becomes a CharacterTechnique row
    # (Task 2), so it has to be appended here rather than showing up in `grants`.
    # #4099: the caster's own name for each hold, built once rather than per
    # technique. A readied ultimate has no hold and keeps its catalog name.
    holds = {grant.technique_id: grant for grant in grants}
    techniques = [grant.technique for grant in grants]
    readied = readied_ultimate(sheet)
    if readied is not None and readied.technique.action_template_id is not None:
        techniques.append(readied.technique)
    return holds, techniques


def _combat_actions(
    character: ObjectDB,
    ctx: RoundContext | None = _UNSET,  # type: ignore[assignment]
) -> list[PlayerAction]:
    """Return COMBAT ``PlayerAction``s when the character is in an active declaring round.

    Only produces actions when:
    1. The character has a ``CharacterSheet`` (required to resolve combat participation).
    2. ``get_active_round_context`` returns a ``RoundContext`` with
       ``is_declaration_open == True`` (encounter in DECLARING phase).

    Candidate set: techniques the character knows that are combat-usable
    (``technique.action_template is not None``).  This is the SAME gate
    the dispatch path enforces — availability surfaces candidates only;
    authoritative per-target / passive-slot / status validation happens
    at dispatch time (``CombatRoundContext.record_declaration``).

    Args:
        character: The character's ``ObjectDB`` instance.
        ctx: Pre-resolved ``RoundContext`` (or ``None`` if no active round) from the caller.
            Pass ``_UNSET`` (the default) to let this function resolve it.
            Pass the caller's already-resolved context to avoid a redundant DB lookup.
    """
    # Resolve CharacterSheet from the character ObjectDB
    sheet = _get_character_sheet(character)
    if sheet is None:
        return []

    if ctx is _UNSET:
        ctx = get_active_round_context(sheet)
    if ctx is None or not ctx.is_declaration_open:
        return []

    # Per-technique performability filter: skip techniques the character cannot
    # currently perform (dead, or any unmet capability requirement). Combat
    # techniques per character are bounded (a handful), so a clear per-technique
    # loop is acceptable for v1. What is the same for every technique (her kindling, read
    # for the cast resonance options) is read once before the loop, never inside it.
    # Soulfray + fury declaration context (#1543). One soulfray lookup per
    # character; fury tiers are a small authored catalog; anchors are the
    # caster's consented relationships with a non-zero bond.
    from world.combat.services.detonation import volatile_cast_targets  # noqa: PLC0415
    from world.magic.services.capability_requirements import (  # noqa: PLC0415
        technique_performable,
    )
    from world.magic.services.cast_resonance_options import (  # noqa: PLC0415
        kindling_by_resonance,
    )
    from world.magic.services.magic_skills import cast_check_type  # noqa: PLC0415
    from world.magic.services.targeting import (  # noqa: PLC0415
        position_target_shape,
        protective_condition_and_flavor,
    )
    from world.magic.services.technique_personalization import hold_display_name  # noqa: PLC0415
    from world.magic.specialization.services import active_alt_self_resonance  # noqa: PLC0415
    from world.progression.selectors import current_path_for_character  # noqa: PLC0415

    holds, techniques = _combat_techniques(sheet)
    if not techniques:
        return []

    fury_ladder = _fury_ladder()
    fury_tiers = _fury_tier_options(fury_ladder)
    eligible_fury_resonances = _eligible_fury_resonances(sheet, fury_ladder)

    # The caster's Path decides what her magic check rolls, and it is the same for every
    # technique: read it once (#5394).
    path = current_path_for_character(character)
    # The cast is priced as its encounter will charge it (#4799); lethal unless told otherwise.
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

    combat_round = ctx if isinstance(ctx, CombatRoundContext) else None
    lethal = combat_round.participant.encounter.is_lethal if combat_round else True
    # Her kindling is the same for every technique: read it once, in this round when there is one.
    kindling = kindling_by_resonance(sheet, resolution=combat_round)
    # Her worn alternate self's resonance is the default every technique's picker leads with:
    # read it once, with the kindling, not once per technique (#5231).
    alt_resonance = active_alt_self_resonance(sheet)
    result: list[PlayerAction] = []
    # #5125: the Primum lines of one gift in this room, read once for all its techniques.
    lines_cache: dict = {}
    # #4154: the volatile objects each technique can be cast at, read once for every technique.
    volatile_options = (
        volatile_cast_targets(combat_round.participant, techniques) if combat_round else {}
    )
    for technique in techniques:
        if not technique_performable(character, technique):
            continue
        template = technique.action_template  # guaranteed non-None: filtered above
        # #2014, #5394: a caster with a Path rolls the shared magic check, and one with
        # none rolls the template's, the same rule resolve_cast_check rolls at dispatch.
        check_type = cast_check_type(path, technique)
        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            technique_id=technique.pk,
        )
        # Guardian-declaration flavor + fee (#2207, #3573): one batched query per
        # technique (protective_condition_and_flavor's select_related + nested
        # Prefetch) - this loop is per-technique already (technique_performable
        # above), so this adds one more per-technique query on the same cadence,
        # not a new N+1 shape. Both protective_flavor and reactive_anima_cost are
        # derived from the SAME resolved (ConditionTemplate, flavor) tuple, so
        # this call replaces the separate protective_flavor(technique) lookup
        # rather than adding a second query. Flagging for the reviewer per the
        # task brief rather than silently shipping: if this loop is ever hoisted
        # to a batched form, this traversal would need batching too.
        protective = protective_condition_and_flavor(technique)
        protective_template, protective_flavor = protective or (None, None)
        # Priced once: the card's cost and the Soulfray warning it carries (#5397).
        preview = _cast_preview(
            character,
            technique,
            lethal=lethal,
            lines_cache=lines_cache,
            sheet=sheet,
            alt_resonance=alt_resonance,
        )
        result.append(
            PlayerAction(
                backend=ActionBackend.COMBAT,
                check_type=check_type,
                display_name=hold_display_name(holds.get(technique.pk), fallback=technique.name),
                ref=ref,
                action_template=template,
                action_category=technique.action_category,
                reach=technique.reach,
                protective_flavor=protective_flavor,
                reactive_anima_cost=_reactive_anima_cost(protective_template),
                position_target_shape=position_target_shape(technique),
                soulfray_warning=preview.soulfray_warning,
                available_fury_tiers=fury_tiers,
                eligible_fury_resonances=eligible_fury_resonances,
                # A Strike names no resonance, so a technique that enchants one is always worked
                # in the default resonance and offers no options (#5231).
                cast_resonance_options=_cast_resonance_option_tuple(
                    character,
                    technique,
                    sheet=sheet,
                    kindling=kindling,
                    alt_resonance=alt_resonance,
                    lines_cache=lines_cache,
                ),
                is_ultimate=technique.is_ultimate,
                volatile_object_options=tuple(volatile_options.get(technique.pk, ())),
                cast_preview=preview,
                enchants_strike=technique.enchants_strike,
                enchant_damage_types=_enchant_damage_types(technique),
            )
        )

    return result


def _reactive_anima_cost(protective_template: ConditionTemplate | None) -> int | None:
    """The anima a guardian declaration's protective condition costs when it reacts, if any."""
    return protective_template.reactive_anima_cost if protective_template else None


def _cast_resonance_option_tuple(  # noqa: PLR0913 - the caller hands in what it reads once
    character: ObjectDB,
    technique: Technique,
    *,
    sheet: CharacterSheet,
    kindling: dict[int, KindledResonance],
    alt_resonance: Resonance | None | object,
    lines_cache: dict,
) -> tuple[CastResonanceOption, ...]:
    """The resonances a cast may be worked in (#5231).

    A Strike names no resonance, so a technique that enchants one is always worked in the
    default resonance and offers no options.
    """
    from world.magic.services.cast_resonance_options import (  # noqa: PLC0415
        cast_resonance_options,
    )

    if technique.enchants_strike:
        return ()
    return tuple(
        cast_resonance_options(
            character,
            technique,
            sheet=sheet,
            kindling=kindling,
            alt_resonance=alt_resonance,
            lines_cache=lines_cache,
        )
    )


def _enchant_damage_types(technique: Technique) -> tuple[str, ...]:
    """The damage types a weapon technique adds to a Strike (#5026), lower case, once each;
    empty for any other technique."""
    if not technique.enchants_strike:
        return ()
    words: list[str] = []
    for profile in technique.cached_damage_profiles:
        if profile.damage_type is not None and profile.damage_type.name.lower() not in words:
            words.append(profile.damage_type.name.lower())
    return tuple(words)


def _cast_preview(  # noqa: PLR0913 - the caller hands in what it reads once per list
    character: ObjectDB,
    technique: Technique,
    *,
    lethal: bool,
    lines_cache: dict | None = None,
    sheet: CharacterSheet | None | object = SHEET_UNSET,
    alt_resonance: Resonance | None | object = ALT_RESONANCE_UNSET,
) -> CastPreview:
    """The intensity, control and anima cost this cast would run at now (#4799).

    Priced by the cast's own cost function, so the card agrees with the charge: the
    cheaper of the variant and base form, and capped at current anima in a non-lethal
    fight. Declared strain is added at declaration, not here. ``lines_cache`` is one dict a
    caller pricing a whole list keeps, so the Primum lines are read once per gift (#5125). Such
    a caller also passes the ``sheet`` and worn alternate self's resonance it read once, so no
    technique costs a sheet or alternate-self query (#3771).
    """
    from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415
    from world.magic.services.surroundings import cast_surroundings_lines  # noqa: PLC0415
    from world.magic.services.techniques import _calculate_technique_cost  # noqa: PLC0415

    stats, anima, cost, _strain, plan = _calculate_technique_cost(
        character=character,
        technique=technique,
        strain_commitment=0,
        lethal=lethal,
        apply_variant=True,
        preferred_resonance=None,
        lines_cache=lines_cache,
    )
    return CastPreview(
        intensity=stats.intensity,
        control=stats.control,
        effective_anima_cost=cost.effective_cost,
        # The cast costs more than she has: name the stage the shortfall would leave her in.
        soulfray_warning=get_soulfray_warning(
            character, requested_cost=cost.cost_before_clamp, anima=anima, lethal=lethal
        ),
        surroundings=tuple(
            cast_surroundings_lines(
                character,
                technique,
                plan,
                lines_cache=lines_cache,
                sheet=sheet,
                alt_resonance=alt_resonance,
            )
        ),
    )


def _clash_contribution_actions(
    character: ObjectDB,
    ctx: RoundContext | None = _UNSET,  # type: ignore[assignment]
) -> list[PlayerAction]:
    """Return COMBAT ``PlayerAction``s for each active clash in the character's encounter.

    For each ``ACTIVE`` clash the character's encounter contains, emits TWO descriptors:
    one ``FOCUSED`` slot and one ``PASSIVE`` slot.  The PC picks which to commit at
    declaration time (via ``declare_clash_contribution``); surfacing both lets the UI
    present the choice.

    If the PC has already submitted a ``ClashContributionDeclaration`` for a given
    clash this round, we still emit both slot descriptors (v1: no suppression).
    The frontend can highlight which slot is already declared and allow re-declaration
    until the round resolves.

    POV note (spec §4): every PC in the encounter sees every active clash.
    v1 has no positioning, so this is intentional — all PCs are potential contributors.

    ``check_type`` is ``None`` on these descriptors: the check type is determined by
    whichever technique the PC selects at declaration time, not at opportunity-surfacing
    time.  Clash contributions surface the *opportunity*, not the *mechanism*.

    ActionRef encoding
    ------------------
    Each descriptor carries an ``ActionRef`` with ``backend=COMBAT``,
    ``clash_id=<Clash.pk>``, and ``clash_action_slot=<ClashActionSlot value>``.
    A future dispatcher reads these fields to route to ``declare_clash_contribution``.

    Args:
        character: The character's ``ObjectDB`` instance.
        ctx: Pre-resolved ``RoundContext`` (or ``None`` if no active round) from the caller.
            Pass ``_UNSET`` (the default) to let this function resolve it.
            Pass the caller's already-resolved context to avoid a redundant DB lookup.
    """
    sheet = _get_character_sheet(character)
    if sheet is None:
        return []

    # Clash contribution declarations are only meaningful during DECLARING phase —
    # same gate as _combat_actions.  Return early if the window is closed.
    if ctx is _UNSET:
        ctx = get_active_round_context(sheet)
    if ctx is None or not ctx.is_declaration_open:
        return []

    # Deferred imports: keep the actions package free of combat models at the top level.
    from world.combat.constants import (  # noqa: PLC0415
        ClashActionSlot,
        ClashStatus,
        ParticipantStatus,
    )
    from world.combat.models import Clash, CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    # Find an active participant in a non-completed encounter.
    participant = (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
            encounter__status__in={
                RoundStatus.DECLARING,
                RoundStatus.RESOLVING,
                RoundStatus.BETWEEN_ROUNDS,
            },
        )
        .select_related("encounter")
        .order_by("-encounter__created_at")
        .first()
    )
    if participant is None:
        return []

    encounter = participant.encounter

    active_clashes = list(
        Clash.objects.filter(
            encounter=encounter,
            status=ClashStatus.ACTIVE,
        ).select_related("npc_opponent")
    )
    if not active_clashes:
        return []

    # FOCUSED-only emission. Per the combat-resolution-loop design spec, a
    # clash is something a PC is bound to by their focused action — there is
    # no separate "passive contribution" concept. The PASSIVE descriptor was
    # emitted in earlier code (and surfaced "Commit / Lend" as a player
    # choice) but the dichotomy is wrong by design. The `ClashActionSlot.PASSIVE`
    # enum value stays in the data model for v1 (no schema churn) but is
    # unreachable from the public surface.
    result: list[PlayerAction] = []
    for clash in active_clashes:
        opponent_name = clash.npc_opponent.name
        flavor_label = clash.get_flavor_display()
        progress_summary = f"Progress: {clash.progress} / {clash.pc_win_threshold} (PC target)"

        display_name = f"Commit to {flavor_label}: {opponent_name}"
        description = (
            f"Use your focused action slot to contribute to this clash. {progress_summary}."
        )

        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED.value,
        )
        result.append(
            PlayerAction(
                backend=ActionBackend.COMBAT,
                display_name=display_name,
                description=description,
                ref=ref,
                # check_type is None: technique chosen at declaration time determines the check.
                check_type=None,
                # v1: every PC in the encounter sees every active clash. The
                # principal-vs-helper-vs-ineligible role distinction is deferred
                # to a follow-up PR; for now every active clash surfaces a
                # commit option to every encounter participant.
                prerequisite_met=True,
                prerequisite_reasons=[],
            )
        )

    return result


def _dispatch_clash_contribution(
    ctx: Any,
    ref: ActionRef,
    kwargs: dict[str, Any],
) -> DispatchResult:
    """Write a ``ClashContributionDeclaration`` for the given clash ref.

    Extracted from ``dispatch_player_action`` to keep its cyclomatic complexity
    within ruff's C901 limit.  Called only when ``ref.clash_id is not None`` and
    ``ctx.is_declaration_open`` is ``True`` (both guaranteed by the caller).

    A paid pull is tested by a place that tests casts only once the contribution is
    written (#3771).

    When ``cast_pull`` is present in *kwargs*, commits the pull immediately via
    ``world.combat.pull_helpers.commit_combat_pull`` so the clash read-path
    (``_sum_active_flat_bonuses`` / ``compute_intensity_for_clash``) reflects the
    pull during round resolution.  The one-pull-per-round unique constraint on
    ``CombatPull`` enforces the cap; a duplicate attempt raises
    ``ActionDispatchError(PULL_ALREADY_COMMITTED)``.

    ``cast_pull`` is intentionally NOT forwarded into ``declare_clash_contribution``
    — the bonus comes from the ``CombatPull`` read-path, not from the declaration
    kwargs, to avoid double-charging.

    Raises:
        ActionDispatchError: With ``UNKNOWN_ACTION_REF`` if ``technique_id`` is
            missing from ``kwargs``, ``ctx`` is not a ``CombatRoundContext``, or
            either the ``Clash`` or ``Technique`` pk does not exist.
        ActionDispatchError: With ``PULL_ALREADY_COMMITTED`` when the player has
            already committed a pull this round.
        ActionDispatchError: With ``PULL_INVALID`` when the pull declaration is
            invalid (e.g. thread not anchored to the technique, insufficient balance).
    """
    from world.combat.models import Clash  # noqa: PLC0415
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.combat.services import declare_clash_contribution  # noqa: PLC0415
    from world.magic.models.techniques import Technique  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    technique_id = kwargs.get("technique_id")
    if technique_id is None:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    # isinstance guard narrows the type for ty so ctx.participant is accessible.
    # ctx is non-None with is_declaration_open=True — guaranteed by the caller.
    if not isinstance(ctx, CombatRoundContext):
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    try:
        clash = Clash.objects.get(pk=ref.clash_id)
    except Clash.DoesNotExist as exc:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

    try:
        technique = Technique.objects.get(pk=technique_id)
    except Technique.DoesNotExist as exc:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

    # Commit an optional thread pull at declaration time.  The pull bonus is
    # sourced from the CombatPull read-path during resolution; do not forward
    # cast_pull into declare_clash_contribution (avoids double-charge).
    # resolve_pull_from_kwargs normalises both the telnet path (pre-built
    # CastPullDeclaration in kwargs["cast_pull"]) and the web path (raw IDs:
    # pull_tier / pull_thread_ids, of any resonances) into one optional declaration.
    from world.combat.constants import PullBurnAction  # noqa: PLC0415
    from world.combat.pull_helpers import (  # noqa: PLC0415
        commit_combat_pull,
        resist_declared_pull,
        resolve_pull_from_kwargs,
    )

    sheet = ctx.participant.character_sheet
    cast_pull = resolve_pull_from_kwargs(sheet, kwargs)
    if cast_pull is not None:
        # The clash's target is always its NPC opponent (#1831) — Clash is a
        # PC(s)-vs-one-NPC primitive; there is no ally leg to consider here.
        commit_combat_pull(
            cast_pull=cast_pull,
            participant=ctx.participant,
            encounter=ctx.participant.encounter,
            technique_id=technique_id,
            burned_for=PullBurnAction.CLASH,
            target=clash.npc_opponent.objectdb,
            cast_check=resolve_cast_check(sheet.character, technique),
            resist_now=False,
        )

    declare_clash_contribution(
        participant=ctx.participant,
        clash=clash,
        action_slot=ref.clash_action_slot,
        technique=technique,
        strain_commitment=kwargs.get("strain_commitment", 0),
    )
    if cast_pull is not None:
        # #3771: only an accepted declaration is tested by the place.
        resist_declared_pull(cast_pull, sheet)
    return DispatchResult(backend=ActionBackend.COMBAT, deferred=True)


def _find_available_action_for_ref(character: ObjectDB, ref: ActionRef) -> AvailableAction:
    """Find the ``AvailableAction`` matching *ref* from the character's current availability.

    Calls ``get_available_actions`` (the canonical challenge-availability computation)
    and matches by ``(challenge_instance_id, approach_id)``.  Raises
    ``ActionDispatchError(UNKNOWN_ACTION_REF)`` if no match — this is the stale/forged-ref
    safety property: a player can only dispatch an action currently available to them.

    Carries resolved model instances on the returned ``AvailableAction`` — no additional
    queries needed to recover ``resolve_challenge`` inputs.

    Args:
        character: The character's ``ObjectDB`` instance.
        ref: The incoming CHALLENGE ``ActionRef`` carrying the ids to match.

    Returns:
        The matching ``AvailableAction`` with ``resolved_challenge_instance`` and
        ``resolved_challenge_approach`` populated.

    Raises:
        ActionDispatchError: With ``UNKNOWN_ACTION_REF`` if no match found.
    """
    location = character.db_location
    if location is None:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    available = reachable_available_actions(character, location)
    for avail in available:
        if (
            avail.challenge_instance_id == ref.challenge_instance_id
            and avail.approach_id == ref.approach_id
            # A greyed-out entry (unmet prerequisites) is shown, never dispatchable (#4154).
            and avail.prerequisite_met
        ):
            return avail

    raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)


def _avail_to_player_action(avail: AvailableAction) -> PlayerAction:
    """Build a ``PlayerAction`` from an ``AvailableAction`` (DRY with ``_challenge_actions``).

    Shared adapter used by both ``_challenge_actions`` (for the availability read path)
    and ``dispatch_player_action`` (for the deferred declaration path).  Raises
    ``ActionDispatchError(UNKNOWN_ACTION_REF)`` if ``resolved_check_type`` is missing
    (defensive; should not happen for a validly-matched ``AvailableAction``).

    Branches on ``avail.challenge_instance_id is None`` (#2503): a bare-object
    affordance has no authored ``ChallengeInstance`` yet, so it gets a
    WORLD_INTERACTION ``ActionRef`` (``application_id`` + ``target_object_id``)
    instead of a CHALLENGE one — CHALLENGE's ``__post_init__`` requires a non-None
    ``challenge_instance_id``, which a synthesized affordance never has.

    Args:
        avail: A matched ``AvailableAction`` from ``get_available_actions``.

    Returns:
        A ``PlayerAction`` suitable for passing to ``record_declaration``.
    """
    check_type = avail.resolved_check_type
    if check_type is None:
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    if avail.challenge_instance_id is None and avail.target_object is not None:
        ref = ActionRef(
            backend=ActionBackend.WORLD_INTERACTION,
            application_id=avail.application_id,
            target_object_id=avail.target_object.pk,
        )
        return PlayerAction(
            backend=ActionBackend.WORLD_INTERACTION,
            check_type=check_type,
            display_name=avail.display_name,
            ref=ref,
            action_template=avail.resolved_action_template,
            description=avail.custom_description,
            check_card=avail.check_card,
            prerequisite_met=avail.prerequisite_met,
            prerequisite_reasons=avail.prerequisite_reasons,
            target_object_id=avail.target_object.pk,
        )

    instance = avail.resolved_challenge_instance
    ref = ActionRef(
        backend=ActionBackend.CHALLENGE,
        challenge_instance_id=avail.challenge_instance_id,
        approach_id=avail.approach_id,
    )
    return PlayerAction(
        backend=ActionBackend.CHALLENGE,
        check_type=check_type,
        display_name=avail.display_name,
        ref=ref,
        action_template=avail.resolved_action_template,
        description=avail.custom_description,
        check_card=avail.check_card,
        prerequisite_met=avail.prerequisite_met,
        prerequisite_reasons=avail.prerequisite_reasons,
        target_object_id=instance.target_object_id if instance is not None else None,
    )


def _find_combat_player_action_for_ref(character: ObjectDB, ref: ActionRef) -> PlayerAction:
    """Find the COMBAT ``PlayerAction`` matching *ref* from the character's current availability.

    Calls ``get_player_actions(character)`` and matches by ``ref.technique_id``.  This
    reuses the same availability gate as the read path — only surfaced techniques are
    dispatchable.  Raises ``ActionDispatchError(UNKNOWN_ACTION_REF)`` if not matched.

    Args:
        character: The character's ``ObjectDB`` instance.
        ref: The incoming COMBAT ``ActionRef`` carrying the technique id to match.

    Returns:
        The matching ``PlayerAction``.

    Raises:
        ActionDispatchError: With ``UNKNOWN_ACTION_REF`` if no matching COMBAT action found.
    """
    if ref.clash_id is not None:
        # Clash-contribution dispatch: match against the read-path emitter so that
        # only surfaced clashes are dispatchable (same security gate as technique dispatch).
        clash_actions = _clash_contribution_actions(character)
        for action in clash_actions:
            if (
                action.ref.clash_id == ref.clash_id
                and action.ref.clash_action_slot == ref.clash_action_slot
            ):
                return action
        raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    # Calls get_player_actions (which also computes challenge actions via _challenge_actions).
    # The redundant challenge computation on this dispatch path is acceptable; flag if it
    # becomes a measurable bottleneck.
    all_actions = get_player_actions(character, with_cards=False)
    for action in all_actions:
        if action.backend == ActionBackend.COMBAT and action.ref.technique_id == ref.technique_id:
            return action
    raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)


def _get_character_sheet(character: ObjectDB) -> CharacterSheet | None:
    """Return the ``CharacterSheet`` for *character*, or ``None`` if unavailable.

    Uses the reverse OneToOne relation ``sheet_data`` that ``CharacterSheet``
    attaches to ``ObjectDB`` via ``CharacterSheet.character`` (related_name="sheet_data").
    """
    try:
        return character.sheet_data  # type: ignore[attr-defined]
    except AttributeError:
        # RelatedObjectDoesNotExist (raised when CharacterSheet doesn't exist) is a
        # subclass of AttributeError, so this catches both "no sheet" and "no relation".
        # Bare `except Exception` was wrong: it masked DB errors (OperationalError etc.)
        # as "no sheet → empty list".
        return None


# ---------------------------------------------------------------------------
# Positioning-action adapter (move_to_position for directly adjacent positions)
# ---------------------------------------------------------------------------


def _hops_left_note(character: ObjectDB) -> str:
    """ "2 hops left this round." for a character in a declaring encounter, else ""."""
    left = _declaring_hops_left(character)
    if left is None:
        return ""
    return f"{left} hop left this round." if left == 1 else f"{left} hops left this round."


_CROSSING_VERB = {
    CreatureTraversal.CLIMBS: "Climb over",
    CreatureTraversal.LEAPS: "Leap over",
    CreatureTraversal.PHASES: "Phase through",
}


_HELD_BY_NOTE = "Held by {name}: you'd stop there."
_MOVE_KEY = "move_to_position"


def _held_place_holders(character: ObjectDB) -> dict[int, str]:
    """Who holds each place held against ``character``, by position pk (#4663)."""
    from world.combat.services.held_ground import held_place_holders  # noqa: PLC0415

    return held_place_holders(character)


def _move_description(neighbor: Position, move_note: str, holders: dict[int, str]) -> str:
    """A move entry's note: who holds the place, else the hops left, else nothing.

    The place's own prose is not repeated on the button; the map already shows it.
    """
    if neighbor.pk in holders:
        return _HELD_BY_NOTE.format(name=holders[neighbor.pk])
    return move_note


def _declaring_hops_left(character: ObjectDB) -> int | None:
    """Hops left this round in a declaring encounter, or None outside one."""
    from world.combat.services.movement_budget import (  # noqa: PLC0415
        active_combat_participant,
        hops_left,
    )
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    participant = active_combat_participant(character)
    if participant is None or participant.encounter.status != RoundStatus.DECLARING:
        return None
    return hops_left(participant)


def _flight_entry(
    key: str, label: str, move_met: bool, move_reason: str, move_note: str
) -> PlayerAction:
    """A take-off or landing entry for the move list (#4663)."""
    return PlayerAction(
        backend=ActionBackend.REGISTRY,
        display_name=label,
        ref=ActionRef(backend=ActionBackend.REGISTRY, registry_key=key),
        description=move_note,
        action_category=ActionCategory.PHYSICAL,
        prerequisite_met=move_met,
        prerequisite_reasons=[] if move_met else [move_reason],
        is_movement=True,
    )


def _crossing_entry(  # noqa: PLR0913 - the list's shared refusal state rides along
    neighbor: Position,
    cost: int,
    traversal: str,
    hops: int | None,
    move_met: bool,
    move_reason: str,
    move_note: str,
    holders: dict[int, str],
) -> PlayerAction:
    """A climber's or leaper's way over a wall with a way past it (#4663).

    Its note is a step's (``_move_description``): who holds the place, else the hops left.
    """
    verb = _CROSSING_VERB.get(traversal, "Cross")
    met, reasons = move_met, [] if move_met else [move_reason]
    if met and hops is not None and cost > hops:
        met, reasons = False, [f"That crossing takes {cost} hops; you have {hops} left."]
    return PlayerAction(
        backend=ActionBackend.REGISTRY,
        display_name=f"{verb} to {neighbor.name} ({cost} hop{'' if cost == 1 else 's'})",
        ref=ActionRef(
            backend=ActionBackend.REGISTRY,
            registry_key="move_to_position",
            position_id=neighbor.pk,
        ),
        description=_move_description(neighbor, move_note, holders),
        action_category=ActionCategory.PHYSICAL,
        prerequisite_met=met,
        prerequisite_reasons=reasons,
        is_movement=True,
    )


def _pass_ways(character: ObjectDB) -> list[PassOption]:
    """Her ways past held ground (``held_ground_pass.pass_choices``, #4663)."""
    from world.combat.services.held_ground_pass import pass_choices  # noqa: PLC0415

    return pass_choices(character)


def _pass_entry(  # noqa: PLR0913 - the list's shared refusal state rides along
    neighbor: Position,
    holders: dict[int, str],
    options: list[PassOption],
    cost: int,
    hops: int | None,
    move_met: bool,
    move_reason: str,
) -> list[PlayerAction]:
    """Offer "Get past <holder> into <place>" when ``neighbor`` is held and she has a way.

    ``options`` is her ``held_ground_pass.pass_choices``, read once per list (#4663):
    empty unless a pass challenge is designated and one of its approaches matches a
    capability she holds. The description names the approach she would roll.
    """
    if neighbor.pk not in holders or not options:
        return []
    met, reasons = move_met, [] if move_met else [move_reason]
    if met and hops is not None and cost > hops:
        met, reasons = False, [f"That crossing takes {cost} hops; you have {hops} left."]
    entry = PlayerAction(
        backend=ActionBackend.REGISTRY,
        display_name=f"Get past {holders[neighbor.pk]} into {neighbor.name}",
        ref=ActionRef(
            backend=ActionBackend.REGISTRY,
            registry_key="pass_held_ground",
            position_id=neighbor.pk,
        ),
        description=options[0].approach.display_name,
        action_category=ActionCategory.PHYSICAL,
        prerequisite_met=met,
        prerequisite_reasons=reasons,
        is_movement=True,
    )
    return [entry]


def _stunt_entries(
    character: ObjectDB, move_met: bool, move_reason: str, *, with_cards: bool = False
) -> list[PlayerAction]:
    """One "<Feature> to <Place>" entry per stunt she could make from her place (#4675).

    Read from ``stunts.stunt_options``: nothing when no feature in her place pairs with a
    capability she holds. The note names the capability she qualifies with and, when
    ``with_cards``, the roll's difficulty word with its rank gap.
    A stunt costs one hop, so it carries the step's refusal (``move_met``/``move_reason``).
    """
    from world.areas.positioning.stunts import stunt_options  # noqa: PLC0415

    entries = []
    for option in stunt_options(character, with_cards=with_cards):
        approach = option.approach
        capability_name = approach.application.capability.name
        card = option.check_card
        description = capability_name
        if card is not None:
            description = head_label(capability_name, card.difficulty_word, card.rank_gap)
        entries.append(
            PlayerAction(
                backend=ActionBackend.REGISTRY,
                display_name=f"{option.feature.feature_type.name} to {option.destination.name}",
                ref=ActionRef(
                    backend=ActionBackend.REGISTRY,
                    registry_key="perform_stunt",
                    position_id=option.destination.pk,
                    feature_id=option.feature.pk,
                    approach_id=approach.pk,
                ),
                description=description,
                action_category=ActionCategory.PHYSICAL,
                prerequisite_met=move_met,
                prerequisite_reasons=[] if move_met else [move_reason],
                is_movement=True,
            )
        )
    return entries


def _blink_entries(
    character: ObjectDB, offered: set[int], context: _PositionMoveContext
) -> list[PlayerAction]:
    """One "Blink to <place>" entry per place only her blink reaches this step (#5019, #5066).

    ``offered`` holds the places the list already offers a walk, climb or leap to; walking
    wins there. Each of her blink sources (a source matching a turn-move application that
    blinks) offers the places its standing strength reaches; the roll on the blink itself
    may land her short. The label names what one blink costs: a technique's cast cost
    (out of a fight her control usually makes it free), else physical fatigue in a fight.
    Lack of anima never greys it out (owner ruling 2026-11-08): a technique blink carries
    her Soulfray stage warning, as a cast does. It costs one hop in a fight, so it carries
    the step's refusal too, and a held place's note.
    """
    from world.areas.positioning.constants import BLINK_ENTRY, BLINK_ENTRY_PAID  # noqa: PLC0415
    from world.areas.positioning.services import blink_landings  # noqa: PLC0415
    from world.areas.positioning.traversal import (  # noqa: PLC0415
        reach_for_strength,
        turn_movement_sources,
    )
    from world.combat.services.movement_use import gear_condition_with_cost  # noqa: PLC0415
    from world.combat.services.reactions import FREE_USE, movement_use_cost  # noqa: PLC0415
    from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415

    if CreatureTraversal.BLINKS not in context.traversals:
        return []  # her traversals already say no source of hers blinks
    in_fight = context.hops is not None
    entries = []
    seen = set(offered)
    stage_warning = get_soulfray_warning(character)
    met, reasons = context.move_met, [] if context.move_met else [context.move_reason]
    for movement in turn_movement_sources(character, CreatureTraversal.BLINKS):
        cost = movement_use_cost(character, movement, in_fight=in_fight)
        spends_anima = movement.technique_id is not None or gear_condition_with_cost(
            character, movement
        )
        warning = stage_warning if spends_anima else None
        free = cost in (FREE_USE, "0 anima")  # noqa: STRING_LITERAL - a zero-cost cast
        reach = reach_for_strength(movement.standing_strength)
        for place in blink_landings(character, reach):
            if place.pk in seen:
                continue
            seen.add(place.pk)
            label = BLINK_ENTRY if free else BLINK_ENTRY_PAID
            entries.append(
                PlayerAction(
                    backend=ActionBackend.REGISTRY,
                    display_name=label.format(place=place.name, cost=cost),
                    ref=ActionRef(
                        backend=ActionBackend.REGISTRY,
                        registry_key="move_to_position",
                        position_id=place.pk,
                    ),
                    description=_move_description(place, context.move_note, context.holders),
                    action_category=ActionCategory.PHYSICAL,
                    prerequisite_met=met,
                    prerequisite_reasons=reasons,
                    is_movement=True,
                    soulfray_warning=warning,
                )
            )
    return entries


@dataclasses.dataclass(frozen=True)
class _PositionMoveContext:
    traversals: frozenset[str]
    hops: int | None
    move_met: bool
    move_reason: str
    move_note: str
    holders: dict[int, str]
    pass_ways: list[PassOption]


def _open_position_entries(
    current: Position, context: _PositionMoveContext, airborne: bool
) -> list[PlayerAction]:
    """Offer reachable adjacent moves and ways past held positions."""
    from world.areas.positioning.constants import PositionKind  # noqa: PLC0415
    from world.areas.positioning.services import (  # noqa: PLC0415
        adjacent_open_positions,
        roof_between,
    )

    move_met, move_reason, move_note = context.move_met, context.move_reason, context.move_note
    holders, pass_ways, hops = context.holders, context.pass_ways, context.hops
    result: list[PlayerAction] = []
    for edge in adjacent_open_positions(current):
        # Determine which side of the edge is the destination (not current).
        neighbor = edge.position_b if edge.position_a_id == current.pk else edge.position_a
        if neighbor.kind == PositionKind.AERIAL and not airborne:
            continue
        if roof_between(current, neighbor):  # nobody flies through a roof (#4608)
            continue
        ref = ActionRef(
            backend=ActionBackend.REGISTRY,
            registry_key="move_to_position",
            position_id=neighbor.pk,
        )
        result.append(
            PlayerAction(
                backend=ActionBackend.REGISTRY,
                display_name=f"Move to {neighbor.name}",
                ref=ref,
                description=_move_description(neighbor, move_note, holders),
                action_category=ActionCategory.PHYSICAL,
                prerequisite_met=move_met,
                prerequisite_reasons=[] if move_met else [move_reason],
                is_movement=True,
            )
        )
        result.extend(_pass_entry(neighbor, holders, pass_ways, 1, hops, move_met, move_reason))

    return result


def _gated_position_entries(current: Position, context: _PositionMoveContext) -> list[PlayerAction]:
    """Offer crossings or a visible challenge for each gated adjacent edge."""
    from django.db.models import Q  # noqa: PLC0415

    from world.areas.positioning.models import PositionEdge  # noqa: PLC0415
    from world.areas.positioning.traversal import cheapest_crossing  # noqa: PLC0415

    traversals, hops = context.traversals, context.hops
    move_met, move_reason, move_note = context.move_met, context.move_reason, context.move_note
    holders, pass_ways = context.holders, context.pass_ways
    result: list[PlayerAction] = []
    # Surface gated (locked) edges as non-actionable entries so the player
    # can see that a path exists but is currently blocked by a challenge. A
    # sealed wall with a challenge lists too (#4606): its climb is the way over.
    # A climber or leaper goes over it instead, for its crossing cost (#4663).
    gated_edges = PositionEdge.objects.filter(
        Q(position_a=current) | Q(position_b=current),
        gating_challenge__isnull=False,
        gating_challenge__is_active=True,
    ).select_related("position_a", "position_b", "gating_challenge__template")
    for edge in gated_edges:
        neighbor = edge.position_b if edge.position_a_id == current.pk else edge.position_a
        crossing = cheapest_crossing(edge, traversals)
        if crossing is not None:
            cost, traversal = crossing
            result.append(
                _crossing_entry(
                    neighbor,
                    cost,
                    traversal,
                    hops,
                    move_met,
                    move_reason,
                    move_note,
                    holders,
                )
            )
            result.extend(
                _pass_entry(neighbor, holders, pass_ways, cost, hops, move_met, move_reason)
            )
            continue
        challenge_name = edge.gating_challenge.template.name
        # Point the ref at the gating challenge so the UI can offer the approach.
        ref = ActionRef(
            backend=ActionBackend.CHALLENGE,
            challenge_instance_id=edge.gating_challenge_id,
        )
        result.append(
            PlayerAction(
                backend=ActionBackend.CHALLENGE,
                display_name=f"Move to {neighbor.name} (blocked: {challenge_name})",
                ref=ref,
                description=neighbor.description,
                action_category=ActionCategory.PHYSICAL,
                prerequisite_met=False,
                prerequisite_reasons=[f"Gated by challenge: {challenge_name}"],
                is_movement=True,
            )
        )

    return result


def _positioning_actions(character: ObjectDB, *, with_cards: bool = False) -> list[PlayerAction]:
    """Surface a move_to_position ``PlayerAction`` for each directly adjacent open position.

    "Directly adjacent" means a single-hop edge a walker can cross
    (``edge_blocks_crossing``) from the character's current position.  Multi-hop reachability is
    handled by the service's ``reachable_positions`` function (BFS), but this
    action picker only offers single-hop moves so the player makes one step at a time.

    If the character is not placed in any position, surfaces a take_position
    ``PlayerAction`` for each PRIMARY/FEATURE (entry-point) position in the room
    instead (#2005) — the voluntary entry onto the graph. If the room has no
    positioning graph at all (unstaged), returns an empty list — no error is raised.
    """
    from actions.prerequisites import CombatMovementPrerequisite  # noqa: PLC0415
    from world.areas.positioning.constants import PositionKind  # noqa: PLC0415
    from world.areas.positioning.models import Position  # noqa: PLC0415
    from world.areas.positioning.services import (  # noqa: PLC0415
        is_aerial,
        position_of,
    )
    from world.areas.positioning.traversal import (  # noqa: PLC0415
        traversals_of,
    )

    current = position_of(character)
    if current is None:
        entry_positions = Position.objects.filter(
            room=character.location,
            kind__in=(PositionKind.PRIMARY, PositionKind.FEATURE),
        )
        return [
            PlayerAction(
                backend=ActionBackend.REGISTRY,
                display_name=f"Take position: {position.name}",
                ref=ActionRef(
                    backend=ActionBackend.REGISTRY,
                    registry_key="take_position",
                    position_id=position.pk,
                ),
                description=position.description,
                action_category=ActionCategory.PHYSICAL,
            )
            for position in entry_positions
        ]

    # The prerequisite is not run for these hand-built entries, so ask it once here (#4607):
    # a refusal shows on every move, and a live declaring round shows the hops left.
    move_met, move_reason = CombatMovementPrerequisite().is_met(character)
    move_note = _hops_left_note(character) if move_met else ""
    # A place a ready enemy holds ends her movement on entry (#4663); only a declaring
    # round with hops left has a note, and only then does held ground matter.
    holders = _held_place_holders(character) if move_note else {}
    # Her ways past held ground, read once for every held neighbour (#4663).
    pass_ways = _pass_ways(character) if holders else []

    hops = _declaring_hops_left(character)

    # Only an airborne mover steps onto an AERIAL position; nobody else is offered one.
    airborne = is_aerial(character)
    traversals = traversals_of(character)
    move_context = _PositionMoveContext(
        traversals, hops, move_met, move_reason, move_note, holders, pass_ways
    )
    result = _open_position_entries(current, move_context, airborne)

    # Take off or land (#4663): a character with a flight capability above its baseline
    # rises into the air above where she stands; an airborne one comes down.
    # A roof closes the way up or down for everyone (#4608), so neither is offered under one.
    below = current.elevation_anchor if airborne else None
    if airborne and not (below is not None and below.is_roofed):
        result.append(_flight_entry("land", "Land", move_met, move_reason, move_note))
    elif not airborne and CreatureTraversal.FLIES in traversals and not current.is_roofed:
        result.append(_flight_entry("take_flight", "Take flight", move_met, move_reason, move_note))

    result.extend(_gated_position_entries(current, move_context))
    walkable = {
        action.ref.position_id
        for action in result
        if action.ref.registry_key == _MOVE_KEY and action.ref.position_id is not None
    }
    result.extend(_blink_entries(character, walkable, move_context))

    result.extend(_stunt_entries(character, move_met, move_reason, with_cards=with_cards))
    return result


# ---------------------------------------------------------------------------
# Staff-only terrain adapter (set_the_stage quick action)
# ---------------------------------------------------------------------------


def _set_the_stage_actions(character: ObjectDB) -> list[PlayerAction]:
    """Surface a ``set_the_stage`` ``PlayerAction`` when the room has a default blueprint.

    Only emits an action when ALL of the following are true:
    - The actor passes ``MinimumGMLevelPrerequisite(GMLevel.STARTING)`` -- STARTING-tier
      GM trust or higher, staff bypass preserved (#2117; mirrors the gate
      ``SetTheStageAction.get_prerequisites()`` itself enforces, so a caller who can see
      this quick action can always execute it).
    - The actor has a current location.
    - The location has a ``RoomProfile`` with ``default_blueprint`` set.

    A single ``PlayerAction`` is offered using the room's ``default_blueprint``.
    A GM who wants to apply a different blueprint can pass an arbitrary
    ``blueprint_id`` in the kwargs via the API; this surface only provides the
    one-click default-blueprint quick action.
    """
    from actions.prerequisites import MinimumGMLevelPrerequisite  # noqa: PLC0415
    from world.gm.constants import GMLevel  # noqa: PLC0415

    available, _reason = MinimumGMLevelPrerequisite(GMLevel.STARTING).is_met(character)
    if not available:
        return []

    location = character.location
    if location is None:
        return []

    profile = location.room_profile_or_none
    if profile is None:
        return []

    blueprint = profile.default_blueprint
    if blueprint is None:
        return []

    ref = ActionRef(
        backend=ActionBackend.REGISTRY,
        registry_key="set_the_stage",
        blueprint_id=blueprint.pk,
    )
    return [
        PlayerAction(
            backend=ActionBackend.REGISTRY,
            display_name=f"Set the stage: {blueprint.name}",
            ref=ref,
            description=blueprint.description if blueprint.description else "",
            action_category=ActionCategory.PHYSICAL,
        )
    ]


# ---------------------------------------------------------------------------
# GM-place adapter (gm_place_in_position quick action, #3385)
# ---------------------------------------------------------------------------


def _gm_place_in_position_actions(character: ObjectDB) -> list[PlayerAction]:
    """Surface a ``gm_place_in_position`` ``PlayerAction`` for each Position in the room.

    Modeled directly on ``_set_the_stage_actions``. Only emits actions when the
    caller passes ``_actor_may_gm_place`` (staff, or the GM of the active scene in
    the actor's current room) -- the same gate ``GMPlaceInPositionAction.execute()``
    re-checks server-side, so a forged dispatch is still refused even if this
    adapter were bypassed.

    Deliberately no ``target_object_id`` on the emitted ``ActionRef`` -- the target
    (which co-located object to place) is chosen by the caller at dispatch time and
    supplied as a ``target_object_id`` kwarg. ``_dispatch_registry`` merges caller
    kwargs into ``merged_kwargs`` *before* overlaying ``ref.position_id``, so an
    arbitrary REST ``target_object_id`` kwarg already flows straight into
    ``action_obj.run()`` with zero ``ActionRef`` schema change.
    """
    from actions.definitions.positioning import _actor_may_gm_place  # noqa: PLC0415
    from world.areas.positioning.models import Position  # noqa: PLC0415

    if character.location is None:
        return []
    if not _actor_may_gm_place(character):
        return []

    return [
        PlayerAction(
            backend=ActionBackend.REGISTRY,
            display_name=f"Place in position: {position.name}",
            ref=ActionRef(
                backend=ActionBackend.REGISTRY,
                registry_key="gm_place_in_position",
                position_id=position.pk,
            ),
            description=position.description,
            action_category=ActionCategory.PHYSICAL,
        )
        for position in Position.objects.filter(room=character.location)
    ]


def _gm_attach_feature_actions(character: ObjectDB) -> list[PlayerAction]:
    """One ``gm_attach_feature`` entry for a GM in a staged room (#4675).

    Gated as ``_gm_place_in_position_actions`` is (``_actor_may_gm_place``, which
    ``GMAttachFeatureAction.execute()`` re-checks). One entry, not one per place: the
    available-actions list is paged, and per-place entries would push other GM tools off
    its first page. The GM control picks the place, the feature type and an optional
    square, and sends them as kwargs.
    """
    from actions.definitions.positioning import _actor_may_gm_place  # noqa: PLC0415
    from world.areas.positioning.models import Position  # noqa: PLC0415

    room = character.location
    if room is None or not _actor_may_gm_place(character):
        return []
    if not Position.objects.filter(room=room).exists():
        return []
    return [
        PlayerAction(
            backend=ActionBackend.REGISTRY,
            display_name="Add feature",
            ref=ActionRef(backend=ActionBackend.REGISTRY, registry_key="gm_attach_feature"),
            description="",
            action_category=ActionCategory.PHYSICAL,
        )
    ]


def _battle_staging_actions(character: ObjectDB) -> list[PlayerAction]:
    """Surface the four GM battle-staging dispatchables to the web (#2010 review).

    ``get_player_actions`` excludes the generic REGISTRY backend (see the module
    docstring) because most registry actions have no ``ActionTemplate``/``CheckType``
    to resolve into a ``PlayerAction``. The staging pipeline's battle actions
    (``actions/definitions/battles.py``) are UI-driving REGISTRY actions dispatched
    directly by ``StagingPanel`` (``frontend/src/battles/components/StagingPanel.tsx``)
    keyed on ``registry_key`` -- mirrors ``_set_the_stage_actions``'s bespoke-adapter
    precedent exactly (one gate check, hand-built ``PlayerAction``s, no ``CheckType``).

    Gate: ``MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`` -- the same prerequisite every
    staging Action's ``get_prerequisites()`` returns, so a caller who can see these
    entries can always dispatch them (staff bypass comes free from the prerequisite).
    The battle-scoped actions (``stage_battle_map``/``spawn_battle_units``/
    ``enlist_battle_participant``) additionally re-verify ``_actor_may_gm_battle`` at
    ``execute()`` time against the specific battle id in the dispatch kwargs -- this
    adapter only proves general JUNIOR+ trust, not standing over any one battle.

    Only ``create_battle``/``stage_battle_map``/``spawn_battle_units``/
    ``enlist_battle_participant`` are emitted -- the four refs ``StagingPanel``
    actually dispatches. ``browse_battle_catalog`` is a read-only catalog search, not
    a form the panel drives, so it stays off this UI-driving adapter (the blueprint/
    template catalogs are reached via their own list endpoints --
    ``useBattleMapBlueprintsQuery``/``useBattleUnitTemplatesQuery``).
    """
    from actions.prerequisites import MinimumGMLevelPrerequisite  # noqa: PLC0415
    from world.gm.constants import GMLevel  # noqa: PLC0415

    available, _reason = MinimumGMLevelPrerequisite(GMLevel.JUNIOR).is_met(character)
    if not available:
        return []

    staging_keys = (
        ("create_battle", "Create Battle"),
        ("stage_battle_map", "Stage Battle Map"),
        ("spawn_battle_units", "Spawn Battle Units"),
        ("enlist_battle_participant", "Enlist Battle Participant"),
    )
    return [
        PlayerAction(
            backend=ActionBackend.REGISTRY,
            display_name=display_name,
            ref=ActionRef(backend=ActionBackend.REGISTRY, registry_key=key),
            action_category=ActionCategory.PHYSICAL,
        )
        for key, display_name in staging_keys
    ]


# ``identify`` deliberately has no web-panel adapter here — see the module docstring's
# "identify" paragraph (#1107 Task 3 review, Critical finding) and
# ``PersonaContextMenu.tsx``'s dedicated "Identify" menu item.


# ---------------------------------------------------------------------------
# Scene-action adapter (social ActionTemplates with technique enhancements)
# ---------------------------------------------------------------------------


_SOCIAL_CATEGORY = "social"  # noqa: STRING_LITERAL


def _scene_actions(character: ObjectDB) -> list[PlayerAction]:
    """Surface social ``ActionTemplate`` rows as ``PlayerAction``s.

    These are the data-driven social actions (Intimidate, Persuade, Flirt, …).
    For v1 they emit as REGISTRY-backend descriptors keyed by the lowercased
    template name. A follow-up PR may introduce a dedicated backend value.

    Enhancements / target_spec / strain are NOT populated here — they are
    attached uniformly by ``_enrich_player_actions`` so every backend's actions
    pass through one batched pass of the same queries.

    Whoever plays a story NPC is not offered a template the NPC cannot use on a player
    character: one with no ``resist_check_type`` (nothing to roll the flipped check
    against) or no ``consent_category`` (an untagged template could slip romance through
    as resist-only). The ``npc-resist-checks`` Required-content sentinel reports the
    same gap to staff (#4418).
    """
    from actions.definitions.social import settle  # noqa: PLC0415
    from actions.models import ActionTemplate  # noqa: PLC0415
    from actions.registry import SOCIAL_ACTIONS_BY_TEMPLATE_NAME  # noqa: PLC0415
    from world.roster.services.activity import is_story_npc  # noqa: PLC0415
    from world.scenes.action_services import is_contested_social_template  # noqa: PLC0415

    sheet = _get_character_sheet(character)
    actor_is_npc = sheet is not None and is_story_npc(sheet)
    templates = list(ActionTemplate.objects.filter(category=_SOCIAL_CATEGORY))
    if actor_is_npc:
        # The same rule the NPC-on-PC refusal applies: only a contested social template
        # needs both tags; any other template is offered as it is to a PC.
        templates = [
            t
            for t in templates
            if not is_contested_social_template(t)
            or (t.resist_check_type_id is not None and t.consent_category_id is not None)
        ]
    result: list[PlayerAction] = []
    for template in templates:
        # Derive the dispatch key from the registry singleton, not name.lower():
        # multi-word templates ("Restore to Sense") have a distinct registry key
        # ("restore_sense") that a slug transform cannot reproduce (#1172). The
        # Settle template is found by its settles_allegiance flag, never by name
        # (#4091, ruling R7: at most one template may carry it).
        social_action = (
            settle
            if template.settles_allegiance
            else SOCIAL_ACTIONS_BY_TEMPLATE_NAME.get(template.name)
        )
        action_key = social_action.key if social_action is not None else template.name.lower()
        ref = ActionRef(
            backend=ActionBackend.REGISTRY,
            registry_key=action_key,
        )
        result.append(
            PlayerAction(
                backend=ActionBackend.REGISTRY,
                display_name=template.name,
                ref=ref,
                check_type=template.check_type,
                action_template=template,
            )
        )
    return result


# ---------------------------------------------------------------------------
# Enrichment: enhancements + target_spec + strain
# ---------------------------------------------------------------------------


def _enrich_player_actions(
    character: ObjectDB,
    actions: list[PlayerAction],
) -> None:
    """Mutate *actions* in place, attaching enhancements / target_spec / strain.

    Single batched pass:
    - Query the character's known techniques once.
    - Query ActionEnhancement rows joining those techniques once.
    - Bucket enhancements by ``action_template_id`` and ``base_action_key`` so a
      PlayerAction can find its enhancements via either path.
    - Fetch CharacterAnima once for the strain cap snapshot.

    Self-actions / unknown target shapes leave ``target_spec=None``.
    """
    sheet = _get_character_sheet(character)
    if sheet is None:
        return

    known_technique_ids = set(
        CharacterTechnique.objects.filter(character=sheet).values_list("technique_id", flat=True)
    )

    anima = _get_character_anima(character)

    enhancements_by_action_key = _build_enhancement_index(
        character=character,
        known_technique_ids=known_technique_ids,
        anima=anima,
    )

    strain_cap = anima.current if anima is not None else None
    from world.combat.models import StrainConfig  # noqa: PLC0415

    try:
        strain_config = StrainConfig.objects.cached_singleton()
    except StrainConfig.DoesNotExist:
        strain_config = None
    if strain_config is None:
        strain_config = StrainConfig(conversion_base=0, diminishing_step=1, diminishing_floor=0)

    # The consent sweep depends on the actor, the template's consent category and whether
    # the template is contested with no category, so it runs once per such key however many
    # social templates are listed.
    consent_exclusions: dict[tuple[int | None, bool], frozenset[int]] = {}
    for action in actions:
        enhancements = _enhancements_for_action(
            action=action,
            enhancements_by_action_key=enhancements_by_action_key,
        )
        action.enhancements = enhancements
        action.target_spec = _target_spec_for_action(
            action, character=character, consent_exclusions=consent_exclusions
        )
        action.action_category = _action_category_for_action(action)
        if enhancements and strain_cap is not None:
            action.strain = StrainAvailability(
                cap=strain_cap,
                base_effective_cost=min((item.effective_cost for item in enhancements), default=0),
                conversion_base=strain_config.conversion_base,
                diminishing_step=strain_config.diminishing_step,
                diminishing_floor=strain_config.diminishing_floor,
            )


def _build_enhancement_index(
    *,
    character: ObjectDB,
    known_technique_ids: set[int],
    anima: CharacterAnima | None,
) -> dict[str, list[AvailableEnhancement]]:
    """Return an index of available enhancements keyed by ``base_action_key``.

    Pure: one query for ActionEnhancement rows, plus a per-technique runtime
    stats lookup. Identity-map caching keeps the cost low across repeated calls
    in the same request.

    Receives ``anima`` from the caller so we don't issue a duplicate
    CharacterAnima lookup just to compute effective costs.
    """
    from actions.models import ActionEnhancement  # noqa: PLC0415
    from world.magic.services import (  # noqa: PLC0415
        calculate_effective_anima_cost,
        get_runtime_technique_stats,
        get_soulfray_warning,
    )
    from world.magic.services.substance import plan_substance_call_up  # noqa: PLC0415
    from world.scenes.action_availability import AvailableEnhancement  # noqa: PLC0415

    by_action_key: dict[str, list[AvailableEnhancement]] = {}

    if not known_technique_ids:
        return by_action_key

    rows = list(
        ActionEnhancement.objects.filter(
            source_type="technique",
            technique_id__in=known_technique_ids,
        ).select_related("technique")
    )
    if not rows:
        return by_action_key

    stats_cache: dict[int, tuple[int, int, int]] = {}

    for row in rows:
        technique = row.technique
        if technique is None:
            continue
        if technique.pk not in stats_cache:
            stats = get_runtime_technique_stats(technique, character)
            # #5125: a call-up of her gift's substance (to Trace only) rides the cost before
            # control, as in the cast's own cost function. No gift thread: no substance query.
            plan = plan_substance_call_up(
                character=character,
                gift=technique.gift,
                room=character.location,
                control_surplus=max(stats.control - stats.intensity - technique.anima_cost, 0),
                to_trace_only=True,
                with_lines=False,
            )
            stats_cache[technique.pk] = (stats.intensity, stats.control, plan.call_up_anima)
        intensity, control, call_up_anima = stats_cache[technique.pk]

        if anima is not None:
            cost = calculate_effective_anima_cost(
                base_cost=technique.anima_cost + call_up_anima,
                runtime_intensity=intensity,
                runtime_control=control,
                current_anima=anima.current,
            )
            effective_cost = cost.effective_cost
        else:
            effective_cost = 0

        # A cast that costs more than she has names the stage its shortfall would leave her in
        # (#5397); a scene cast is never lethal, so the shortfall is bounded as the charge is.
        warning = (
            get_soulfray_warning(
                character, requested_cost=effective_cost, anima=anima, lethal=False
            )
            if effective_cost > 0
            else None
        )
        available = AvailableEnhancement(
            enhancement=row,
            technique=technique,
            effective_cost=effective_cost,
            soulfray_warning=warning,
        )

        if row.base_action_key:
            by_action_key.setdefault(row.base_action_key, []).append(available)

    return by_action_key


def _enhancements_for_action(
    *,
    action: PlayerAction,
    enhancements_by_action_key: dict[str, list[AvailableEnhancement]],
) -> tuple[AvailableEnhancement, ...]:
    """Return enhancements for *action* via ``base_action_key`` indexing."""
    action_key = _resolve_action_key(action)
    if action_key and action_key in enhancements_by_action_key:
        return tuple(enhancements_by_action_key[action_key])

    return ()


def _resolve_action_key(action: PlayerAction) -> str:
    """Return the action key for *action* used to find ActionEnhancement rows.

    Prefer the dispatch ref's ``registry_key``: for social actions it is the
    canonical registry key (e.g. ``restore_sense``), whereas ``template.name.lower()``
    would yield ``restore to sense`` and miss the ``base_action_key`` index (#1172).
    """
    if action.ref.registry_key:
        return action.ref.registry_key
    template = action.action_template
    if template is not None:
        return template.name.lower()
    return ""


def _tenure_persona_ids(tenure: object) -> set[int]:
    """Return persona PKs attached to *tenure*'s roster entry's character sheet.

    Returns an empty set if the relationship chain is broken.
    """
    try:
        sheet = tenure.roster_entry.character_sheet  # type: ignore[union-attr]
        return set(sheet.personas.values_list("pk", flat=True))
    except (AttributeError, ObjectDoesNotExist):
        # Broken tenure→sheet chain (test/NPC data); read-only helper.
        return set()


def _tenure_blocks_actor(
    tenure: object, actor_tenure: object | None, category: object | None
) -> bool:
    """True if *tenure*'s consent excludes *actor_tenure* for *category*.

    Thin wrapper over :func:`world.consent.services.consent_blocks_targeting` — the
    single-tenure gate decision now lives there (#1909) so later gates (e.g. the steal
    gate) can call it directly without reaching into the dispatch layer. This name
    stays so existing callers (duels, tests) are untouched. The scene-wide picker
    sweep batches the same decision in :func:`_consent_excluded_persona_ids`.
    """
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415

    return consent_blocks_targeting(
        owner_tenure=tenure, category=category, actor_tenure=actor_tenure
    )


class _CategoryConsentData(NamedTuple):
    """Batched per-category consent lookups for a participant sweep (owner-tenure id sets)."""

    effective_mode_by_pref: dict[int, str]
    root_default_mode: str | None
    whitelisted_owner_ids: set[int]
    blacklisted_owner_ids: set[int]
    friend_owner_ids: set[int]
    rival_owner_ids: set[int]


def _load_category_consent_data(
    prefs_by_tenure: dict[int, object],
    tenure_ids: list[int],
    category: object | None,
    actor_tenure: object | None,
) -> _CategoryConsentData:
    """Batch-load the per-category consent data for a participant sweep (#2170, #3957).

    Returns a :class:`_CategoryConsentData` whose ``effective_mode_by_pref`` maps a
    preference id to its *resolved* ConsentMode after tree inheritance (the nearest rule up
    the category's ancestor chain, else the root's ``default_mode``), ``root_default_mode``
    holds that root default for owner tenures with no preference row, and whose four
    owner-id sets record which owner tenures have (respectively) whitelisted, blacklisted,
    friended *actor_tenure*, or hold a mutual hostile relationship label with it
    (``world.relationships.services.mutual_hostile``, #3957 — the RIVALS predicate).
    Everything is empty when *category* is ``None`` (uncategorized → master switch only).
    Rules and whitelist/blacklist are loaded across the whole ancestor chain in one query
    each, independent of participant count; friendship/mutual-hostile-labels are
    category-independent. This mirrors :func:`world.consent.services.consent_blocks_targeting`
    so the picker sweep and the per-tenure gate agree.
    """
    from world.consent.models import (  # noqa: PLC0415
        SocialConsentBlacklist,
        SocialConsentCategoryRule,
        SocialConsentWhitelist,
    )
    from world.scenes.models import Friendship  # noqa: PLC0415

    effective_mode_by_pref: dict[int, str] = {}
    whitelisted_owner_ids: set[int] = set()
    blacklisted_owner_ids: set[int] = set()
    friend_owner_ids: set[int] = set()
    rival_owner_ids: set[int] = set()
    if category is None:
        return _CategoryConsentData(
            effective_mode_by_pref,
            None,
            whitelisted_owner_ids,
            blacklisted_owner_ids,
            friend_owner_ids,
            rival_owner_ids,
        )

    chain = category.ancestor_chain()  # [leaf, …, root]
    chain_ids = [node.pk for node in chain]
    root_default_mode = chain[-1].default_mode

    pref_ids = [pref.pk for pref in prefs_by_tenure.values()]
    if pref_ids:
        # One query: rules across the whole ancestor chain for all of those preferences.
        rules_by_pref_cat: dict[tuple[int, int], str] = {
            (rule.preference_id, rule.category_id): rule.mode
            for rule in SocialConsentCategoryRule.objects.filter(
                preference_id__in=pref_ids, category_id__in=chain_ids
            )
        }
        for pref_id in pref_ids:
            mode = root_default_mode
            for node in chain:  # leaf → root: first rule up the chain wins.
                node_mode = rules_by_pref_cat.get((pref_id, node.pk))
                if node_mode is not None:
                    mode = node_mode
                    break
            effective_mode_by_pref[pref_id] = mode
    if actor_tenure is not None:
        # One query each: whitelist / blacklist entries naming the actor anywhere on the
        # chain (a parent whitelist admits the actor for its children too), plus friendships
        # / mutual rivalries the owner tenures hold toward the actor (category-independent).
        whitelisted_owner_ids = set(
            SocialConsentWhitelist.objects.filter(
                owner_tenure_id__in=tenure_ids,
                allowed_tenure=actor_tenure,
                category_id__in=chain_ids,
            ).values_list("owner_tenure_id", flat=True)
        )
        blacklisted_owner_ids = set(
            SocialConsentBlacklist.objects.filter(
                owner_tenure_id__in=tenure_ids,
                blocked_tenure=actor_tenure,
                category_id__in=chain_ids,
            ).values_list("owner_tenure_id", flat=True)
        )
        friend_owner_ids = set(
            Friendship.objects.filter(
                friender_tenure_id__in=tenure_ids,
                friend_tenure=actor_tenure,
            ).values_list("friender_tenure_id", flat=True)
        )
        # Mutual hostile labels (#3957, was Rivalry double opt-in): owner tenures whose
        # sheet holds a hostile label toward the actor's sheet AND whom the actor's sheet
        # holds a hostile label toward — the intersection is the RIVALS set. Two label
        # queries (bounded, independent of tenure_ids' size) rather than one per tenure.
        from django.db.models import F, Q  # noqa: PLC0415

        from world.relationships.constants import TypeValence  # noqa: PLC0415
        from world.relationships.models import RelationshipLabel  # noqa: PLC0415
        from world.relationships.services import known_label_q  # noqa: PLC0415
        from world.roster.models import RosterTenure  # noqa: PLC0415

        actor_sheet = actor_tenure.roster_entry.character_sheet
        hostile = Q(type__valence=TypeValence.HOSTILE)
        # known_label_q's target_ref=None leaves the target unconstrained (any target) while
        # still applying its known-ness checks — the actor's own hostile labels, any direction.
        actor_hostile_target_ids = set(
            RelationshipLabel.objects.filter(known_label_q(actor_sheet.pk, None) & hostile)
            .order_by()
            .values_list("relationship__target_id", flat=True)
        )
        # The mirror "any source, target fixed" case has no native shortcut (only the target
        # slot takes None) — F("relationship__source_id") self-compares to the same effect.
        hostile_toward_actor_source_ids = set(
            RelationshipLabel.objects.filter(
                known_label_q(F("relationship__source_id"), actor_sheet.pk) & hostile
            )
            .order_by()
            .values_list("relationship__source_id", flat=True)
        )
        mutual_hostile_sheet_ids = actor_hostile_target_ids & hostile_toward_actor_source_ids
        # One query: map the mutually-hostile sheet ids back to the owning tenures.
        rival_owner_ids = {
            tenure_id
            for tenure_id, sheet_id in RosterTenure.objects.filter(pk__in=tenure_ids).values_list(
                "pk", "roster_entry__character_sheet_id"
            )
            if sheet_id in mutual_hostile_sheet_ids
        }
    return _CategoryConsentData(
        effective_mode_by_pref,
        root_default_mode,
        whitelisted_owner_ids,
        blacklisted_owner_ids,
        friend_owner_ids,
        rival_owner_ids,
    )


def _consent_excluded_persona_ids(
    tenures: list,
    tenure_ids: list[int],
    category: object | None,
    actor_tenure: object | None,
) -> set[int]:
    """Persona ids of *tenures* whose consent blocks the actor, decided from batched data.

    Mirrors the per-tenure decision in :func:`world.consent.services.consent_blocks_targeting`
    but loads the preference / category-rule / whitelist / blacklist / friendship data once
    for the whole set (one preference query plus the loads in
    :func:`_load_category_consent_data`).

    Hierarchical (#2170): the effective mode walks the category's ancestor chain (nearest
    rule wins, else the root's ``default_mode``). An owner tenure with NO preference row is
    NOT auto-allowed — it resolves to the root default too (only the ``allow_social_actions``
    master switch is unique to the preference row). This makes the picker sweep honor
    ``default_mode`` in agreement with ``consent_blocks_targeting`` (resolving the earlier
    #1909 divergence where the sweep was allow-only).
    """
    from world.consent.models import SocialConsentPreference  # noqa: PLC0415
    from world.consent.services import decide_consent_block  # noqa: PLC0415

    # One query: preferences for those tenures, keyed by tenure id (missing → root default).
    prefs_by_tenure: dict[int, object] = {
        pref.tenure_id: pref
        for pref in SocialConsentPreference.objects.filter(tenure_id__in=tenure_ids)
    }
    data = _load_category_consent_data(prefs_by_tenure, tenure_ids, category, actor_tenure)

    actor_present = actor_tenure is not None
    excluded: set[int] = set()
    for tenure in tenures:
        pref = prefs_by_tenure.get(tenure.pk)
        if pref is not None and not pref.allow_social_actions:
            excluded.update(_tenure_persona_ids(tenure))
            continue
        if category is None:
            continue  # uncategorized → master switch only
        rule_mode = (
            data.effective_mode_by_pref.get(pref.pk) if pref is not None else data.root_default_mode
        )
        if decide_consent_block(
            rule_mode,
            actor_present=actor_present,
            whitelisted=tenure.pk in data.whitelisted_owner_ids,
            blacklisted=tenure.pk in data.blacklisted_owner_ids,
            is_friend=tenure.pk in data.friend_owner_ids,
            is_rival=tenure.pk in data.rival_owner_ids,
        ):
            excluded.update(_tenure_persona_ids(tenure))
    return excluded


def _block_excludes(
    block: object,
    actor_player_id: int,
    actor_persona_id: int | None,
    persona_ids: set[int],
) -> set[int]:
    """Persona ids a single block removes from the actor's target picker (#1278).

    Either direction. A persona-scoped block applies only while the actor presents the relevant
    face; ``account_level`` covers all of the blocker's faces. Only the exact blocked/blocker
    faces are excluded — never the rest of the player's roster (anti-derivation).
    """
    if block.owner_id == actor_player_id:  # actor is the blocker
        if not block.account_level and block.blocker_persona_id not in (None, actor_persona_id):
            return set()
        if block.blocked_persona_id is None:
            return set(persona_ids)
        return {block.blocked_persona_id} if block.blocked_persona_id in persona_ids else set()
    # actor is the blocked
    if block.account_level:
        return set(persona_ids)
    if block.blocker_persona_id in persona_ids and block.blocked_persona_id in (
        None,
        actor_persona_id,
    ):
        return {block.blocker_persona_id}
    return set()


def _block_excluded_persona_ids(
    actor_tenure: object | None,
    actor_persona_id: int | None,
    tenures: list,
) -> set[int]:
    """Persona ids in the scene the actor cannot target due to an active block (#1278).

    Loads the actor's active blocks once, then matches each participant tenure's personas in
    Python — no per-candidate query. Mutual; the per-block decision is ``_block_excludes``.
    """
    if actor_tenure is None:
        return set()
    from django.db.models import Q  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    from world.scenes.models import Block  # noqa: PLC0415

    actor_player_id = actor_tenure.player_data_id
    blocks = list(
        Block.objects.filter(
            Q(pending_removal_at__isnull=True) | Q(pending_removal_at__gt=timezone.now())
        ).filter(Q(owner_id=actor_player_id) | Q(blocked_player_id=actor_player_id))
    )
    if not blocks:
        return set()

    excluded: set[int] = set()
    for tenure in tenures:
        other_player_id = tenure.player_data_id
        if other_player_id == actor_player_id:
            continue
        persona_ids = _tenure_persona_ids(tenure)
        for block in blocks:
            if {block.owner_id, block.blocked_player_id} == {actor_player_id, other_player_id}:
                excluded |= _block_excludes(block, actor_player_id, actor_persona_id, persona_ids)
    return excluded


def _player_character_persona_ids(tenures: list) -> set[int]:
    """Persona ids of the player characters among *tenures*: every one not a story NPC (#5412).

    One query finds the story NPCs among the tenures' sheets, however many there are.
    """
    from world.roster.services.activity import story_npc_sheet_ids  # noqa: PLC0415

    npc_sheet_ids = story_npc_sheet_ids(
        tenure.roster_entry.character_sheet_id for tenure in tenures
    )
    persona_ids: set[int] = set()
    for tenure in tenures:
        if tenure.roster_entry.character_sheet_id not in npc_sheet_ids:
            persona_ids.update(_tenure_persona_ids(tenure))
    return persona_ids


def _social_consent_exclusions(
    character: ObjectDB,
    category: SocialConsentCategory | None,
    *,
    refuse_player_characters: bool = False,
) -> frozenset[int]:
    """Return persona IDs of characters that don't consent to social actions from *character*.

    Checks SocialConsentPreference for all tenures participating in the character's
    current scene. Returns a frozenset of Persona PKs to exclude from the target picker.
    *category* gates per-category enforcement (mirrors :func:`_tenure_blocks_actor`).

    ``refuse_player_characters`` is set for a contested social template with no category
    (#5412): with no group no consent setting could apply, so every player character in the
    scene is left out, and a story NPC, who has no consent settings, stays listed.

    The preference / category-rule / whitelist lookups are **batched** across the whole
    participant set: a bounded number of queries per sweep (one tenure load, one
    preference load, and — when *category* is set — one category-rule load plus, when the
    actor has a tenure, one whitelist load), rather than the per-tenure fan-out that would
    scale with scene size (#1248).
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415
    from world.roster.services.activity import is_story_npc  # noqa: PLC0415
    from world.scenes.models import Scene, SceneParticipation  # noqa: PLC0415

    location = character.db_location
    if location is None:
        return frozenset()

    scene = Scene.objects.active_for_room(location).order_by("-date_started").first()
    if scene is None:
        return frozenset()

    actor_sheet = _get_character_sheet(character)
    actor_tenure: RosterTenure | None = None
    if actor_sheet is not None:
        actor_tenure = RosterTenure.objects.filter(
            roster_entry__character_sheet=actor_sheet,
            end_date__isnull=True,
        ).first()

    participations = list(SceneParticipation.objects.filter(scene=scene).select_related("account"))
    account_ids = {p.account_id for p in participations if p.account_id is not None}
    if not account_ids:
        return frozenset()

    # One query: every active tenure for the participating accounts.
    tenures = list(
        RosterTenure.objects.filter(
            player_data__account_id__in=account_ids,
            end_date__isnull=True,
        )
    )
    if not tenures:
        return frozenset()
    tenure_ids = [tenure.pk for tenure in tenures]

    # A story NPC's consent is skipped on a category players cannot refuse from NPCs;
    # blocks below still apply (#4418).
    skip_consent = (
        category is not None
        and not category.is_refusable_from_npcs()
        and actor_sheet is not None
        and is_story_npc(actor_sheet)
    )
    consent_excluded = (
        set()
        if skip_consent
        else _consent_excluded_persona_ids(tenures, tenure_ids, category, actor_tenure)
    )
    if refuse_player_characters:
        consent_excluded |= _player_character_persona_ids(tenures)

    # #1278 — a coded block also removes the blocked persona from the actor's target picker.
    actor_persona_id: int | None = None
    if actor_sheet is not None:
        from world.scenes.constants import PersonaType  # noqa: PLC0415

        active_id = actor_sheet.active_persona_id
        if active_id is not None:
            actor_persona_id = active_id
        else:
            primary = actor_sheet.personas.filter(persona_type=PersonaType.PRIMARY).first()
            actor_persona_id = primary.pk if primary is not None else None
    block_excluded = _block_excluded_persona_ids(actor_tenure, actor_persona_id, tenures)

    return frozenset(consent_excluded | block_excluded)


def _target_spec_for_action(
    action: PlayerAction,
    character: ObjectDB | None = None,
    consent_exclusions: dict[tuple[int | None, bool], frozenset[int]] | None = None,
) -> TargetSpec | None:
    """Synthesize a ``TargetSpec`` for *action* by inspecting available metadata.

    Resolution order:
    1. Hand-coded ``Action`` subclass via the dispatch ref's ``registry_key``;
       read its ``target_kind`` and ``target_filters`` class fields.
    2. Data-driven social ``ActionTemplate`` (category=="social"): synthesize
       a PERSONA + SINGLE + in_same_scene/exclude_self + consent exclusions.
    3. COMBAT technique action (``ref.technique_id`` set): synthesize from
       the technique's ``target_type`` and derived relationship. Returns ``None``
       for SELF-targeting techniques (no frontend picker needed).
    4. Anything else: ``None`` (self-action or shape we don't know yet).

    ``consent_exclusions`` is a caller's dict, by consent category id and whether the
    template is contested with no category, that holds each sweep once it has run, so a
    listing of many social templates sweeps once per category. Without one, each call
    sweeps for itself.
    """
    if action.ref.registry_key:
        registry_action = get_action(action.ref.registry_key)
        if registry_action is not None and registry_action.target_kind is not None:
            return TargetSpec(
                kind=registry_action.target_kind,
                cardinality=registry_action.target_type,
                filters=registry_action.target_filters or TargetFilters(),
            )

    template = action.action_template
    if template is not None and _template_is_social(template):
        excluded: frozenset[int] = frozenset()
        if character is not None:
            from world.scenes.action_services import (  # noqa: PLC0415
                is_contested_social_template,
            )

            # A contested template with no category skips every consent setting, so no
            # player character is listed for it (#5412). Its sweep differs from that of a
            # template with no category that is not contested, hence the second key part.
            refuse_pcs = template.consent_category_id is None and is_contested_social_template(
                template
            )
            key = (template.consent_category_id, refuse_pcs)
            if consent_exclusions is not None and key in consent_exclusions:
                excluded = consent_exclusions[key]
            else:
                excluded = _social_consent_exclusions(
                    character,
                    template.consent_category,
                    refuse_player_characters=refuse_pcs,
                )
                if consent_exclusions is not None:
                    consent_exclusions[key] = excluded
        return TargetSpec(
            kind=TargetKind.PERSONA,
            cardinality=TargetType.SINGLE,
            filters=TargetFilters(
                in_same_scene=True,
                exclude_self=True,
                excluded_persona_ids=excluded,
            ),
        )

    if action.backend == ActionBackend.COMBAT and action.ref.technique_id is not None:
        return _target_spec_for_technique_action(action.ref.technique_id)

    return None


def _target_spec_for_technique_action(technique_id: int) -> TargetSpec | None:
    """Build a ``TargetSpec`` for a COMBAT technique action.

    Returns ``None`` for SELF-targeting techniques (no picker needed).
    For all other cardinalities, returns a PERSONA spec with ``in_same_scene=True``
    and ``exclude_self=True`` when the derived relationship is ENEMY or ALLY.
    """
    from actions.constants import ActionTargetType  # noqa: PLC0415
    from world.magic.models.techniques import ConditionTargetKind, Technique  # noqa: PLC0415
    from world.magic.services.targeting import derive_target_relationship  # noqa: PLC0415

    try:
        technique = Technique.objects.get(pk=technique_id)
    except Technique.DoesNotExist:
        return None

    if technique.target_type == ActionTargetType.SELF:
        return None

    relationship = derive_target_relationship(technique)
    exclude_self = relationship in {ConditionTargetKind.ENEMY, ConditionTargetKind.ALLY}
    return TargetSpec(
        kind=TargetKind.PERSONA,
        cardinality=TargetType(technique.target_type),
        filters=TargetFilters(
            in_same_scene=True,
            exclude_self=exclude_self,
        ),
    )


def _action_category_for_action(action: PlayerAction) -> ActionCategory | None:
    """Return the ActionCategory for *action*, preferring the already-set value.

    For COMBAT actions the category is set from the technique at build time.
    For registry actions backed by a code Action singleton, propagate from
    that singleton's ``action_category`` field.
    """
    if action.action_category is not None:
        return action.action_category
    if action.ref.registry_key:
        registry_action = get_action(action.ref.registry_key)
        if registry_action is not None and registry_action.action_category is not None:
            return registry_action.action_category
    return None


def _template_is_social(template: ActionTemplate) -> bool:
    """Return True if *template* is a social-category data-driven action."""
    return template.category == _SOCIAL_CATEGORY


def _get_character_anima(character: ObjectDB) -> CharacterAnima | None:
    """Return the character's CharacterAnima row, or None when unset.

    Shared by ``_build_enhancement_index`` and the strain attachment so the
    identity map serves both reads from a single fetch.
    """
    from world.magic.models import CharacterAnima  # noqa: PLC0415

    try:
        return CharacterAnima.objects.get(character_id=character.pk)
    except CharacterAnima.DoesNotExist:
        return None
