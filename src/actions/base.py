"""Base Action class — self-contained unit owning prerequisites, execution, and events."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused, RefusalReason
from actions.inputs.binding import bind_inputs
from actions.prerequisites import Prerequisite
from actions.types import ActionAvailability, ActionContext, ActionResult, TargetType, character_of
from world.checks.exceptions import ModifierConfigError
from world.scenes.reachability import UnreachableError
from world.scenes.thread_services import InteractionThreadError

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.constants import ActionCategory, TargetKind
    from actions.inputs.kinds import InputKind
    from actions.inputs.requirements import Requirement
    from actions.models import ActionEnhancement, ActionTemplate
    from actions.types import TargetFilters
    from flows.scene_data_manager import SceneDataManager

logger = logging.getLogger(__name__)


@dataclass
class Action:
    """A self-contained action definition.

    Actions own their full lifecycle: prerequisites, intent event emission,
    execution, and result event emission.

    ``action.run()`` is the entry point for the **REGISTRY** path only.  Plain
    telnet :class:`~commands.command.ArxCommand` s call it directly; the web
    frontend and telnet :class:`~commands.command.DispatchCommand` s instead call
    ``dispatch_player_action()``, which routes by backend: REGISTRY →
    ``action.run()``, CHALLENGE → ``resolve_challenge()``, COMBAT →
    ``declare_action()``/``resolve_round()``.  Magic and combat actions never
    reach ``action.run()`` directly.

    Subclasses override ``get_prerequisites()`` and ``execute()`` to define
    what the action checks and does.

    Attributes:
        key: Unique identifier for registry lookup (e.g., "look", "get").
        name: Human-readable name for UI display.
        icon: Icon identifier for frontend context menus.
        category: Grouping category (e.g., "perception", "combat").
        target_type: What kind of target this action operates on.
        objectdb_target_kwargs: Names of kwargs whose ``*_id`` form (e.g., ``target_id``)
            should be resolved by the ``execute_action`` inputfunc from int → ObjectDB
            before dispatch. Names listed here are the *resolved* names — the inputfunc
            looks for ``<name>_id`` on the wire and passes ``<name>=<ObjectDB>`` to
            the action. Kwargs not listed here are passed through raw (so actions
            using non-ObjectDB pks like ``outfit_id`` are not eaten by the resolver).
            Default: empty — opt-in per action.
    """

    key: str
    name: str
    icon: str
    category: str
    target_type: TargetType
    target_kind: TargetKind | None = None
    target_filters: TargetFilters | None = None
    action_category: ActionCategory | None = None

    # Tempo: when True, dispatching this action inside an active scene round costs a
    # turn (triggers the round's resolution check / tick). Default False — pure utility
    # actions (look/say) never cost a turn. CHALLENGE/COMBAT backends are inherently
    # turn-costing and do not consult this flag. Spec: #520 §4.5.
    costs_turn: bool = False

    # Declarative resource cost (#1154): charged by ``run()`` before ``execute()``.
    # ``ap_cost`` spends Action Points — too few and the action fails without executing.
    # ``fatigue_cost`` adds fatigue to ``fatigue_category``'s pool (uncapped). Defaults of
    # 0 / None mean "free", so existing actions are unaffected; magnitudes are placeholder
    # data tuned in a later author pass (#1143).
    ap_cost: int = 0
    fatigue_cost: int = 0
    fatigue_category: str | None = None

    # The name the seed gives this action's ActionTemplate, if it has one. Set by
    # registry-backed, data-driven actions (the social actions). Not blank means "this
    # action resolves through a template"; the template itself is found by its ``key``
    # column, which holds this action's ``key`` (#5381), and by this name only for a
    # row that holds no key. Empty for actions that are not ActionTemplate-backed.
    template_name: str = ""

    # What the action takes, by kwarg name (#5350). ``bind_inputs`` finds each one, checks it
    # against its shape and refuses with a shared line, inside ``run()`` and on the round
    # declaration path. Empty means the action reads its kwargs as it always has.
    inputs: ClassVar[dict[str, InputKind]] = {}
    # What the actor must have for the act at all (a capability), checked beside the inputs.
    needs: ClassVar[tuple[Requirement, ...]] = ()

    objectdb_target_kwargs: ClassVar[frozenset[str]] = frozenset()
    # Kwargs that carry a persona id aimed at a character. ``check_availability`` refuses any
    # of them that names a face the character is not wearing now, with the one look refusal
    # line (#5403). An action that also reads an integer ``target`` as a persona id (the persona
    # menu sends it so) adds ``"target"``. A character already resolved (telnet) is
    # never checked. Give checks its recipient's face itself, with its own neutral line.
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset({"target_persona_id"})
    # ``<name>_persona_id`` kwargs this action resolves itself. Every other one named for an
    # ``objectdb_target_kwargs`` entry reaches the action as the character under ``<name>``
    # (``actions.target_resolution.web_action_kwargs``, #5403).
    persona_ids_it_reads: ClassVar[frozenset[str]] = frozenset()
    # Kwargs holding the sheet number (or numbers) of someone who need not be here. A web
    # number that would say who is under another face is read as one nobody has (#5403).
    unplaced_character_kwargs: ClassVar[frozenset[str]] = frozenset()
    # Set on a GM tool whose GM gate runs before it reads a target: its web dispatch names
    # people wherever they are (#5403).
    gm_gated_targets: ClassVar[bool] = False
    required_input_names: ClassVar[frozenset[str]] = frozenset()

    def get_prerequisites(self) -> list[Prerequisite]:
        """Return the prerequisites that must be met for this action.

        Override in subclasses to define action-specific requirements.
        """
        return []

    def web_refusal(
        self,
        actor: ObjectDB,
        kwargs: dict[str, Any],
    ) -> str | None:
        """The line refusing what a web client sent that telnet cannot send, or None.

        Asked by ``dispatch_player_action`` for a web dispatch only. Telnet names things by
        place in a listing it has just shown, where a web client sends a stored number.
        """
        return None

    def round_declaration(
        self, ctx: Any, **kwargs: Any
    ) -> tuple[Any, dict[str, Any]] | ActionResult | None:
        """Return (PlayerAction, dispatch_kwargs) to defer, ActionResult to short-circuit, or None.

        - ``tuple[PlayerAction, dict]``: record the declaration and return deferred=True.
        - ``ActionResult``: short-circuit (e.g. soulfray gate) — return the result message,
          do NOT record a declaration or call execute().
        - ``None``: fall through to immediate execute().
        """
        return None

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Perform the action's core logic.

        Override in subclasses. Called after prerequisites pass and the
        intent event is not interrupted.

        Args:
            actor: The character performing the action.
            context: The mutable execution context (None for legacy callers).
            **kwargs: Action-specific parameters (target, text, etc.).

        Returns:
            Structured result of the action.
        """
        raise NotImplementedError

    def dispatch_effects(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        scene_data: SceneDataManager | None = None,
    ) -> None:
        """Dispatch this action's inherent, target-gated effect configs.

        Default no-op. Actions with built-in effects (e.g. the social
        ``RestoreSenseAction`` removing a Berserk condition) override this to
        dispatch their ``ActionEnhancement`` effect configs against *target*.

        Called from two places so the effects fire exactly once regardless of
        dispatch route: the action's own ``execute()`` (the registry/``run()``
        path) and the scene consent resolution (``_resolve_action_against_persona``
        in ``world.scenes.action_services``), which resolves the check chain
        directly and never reaches ``execute()``. A single live dispatch only
        ever travels one of those routes, so there is no double-application.
        """

    def resolve_action_template(self) -> ActionTemplate | None:
        """The ActionTemplate this registry action resolves through, or None (#4091).

        Default: None when ``template_name`` is blank (the action has no template).
        Otherwise the template whose ``key`` is this action's own ``key``, so the name
        a player reads on the row is free to change (#5381). A row that holds no key
        (one made by name before the column existed, or by a test factory) is still
        found by ``template_name``. Override when the template is found another way —
        e.g. ``SettleAction``, whose one template is found by ``settles_allegiance``.
        """
        if not self.template_name:
            return None
        from actions.models import ActionTemplate  # noqa: PLC0415

        return ActionTemplate.objects.for_action(key=self.key, name=self.template_name)

    def persona_not_worn_refusal(self, actor: ObjectDB, kwargs: dict[str, Any]) -> str | None:
        """The refusal line when a persona id in ``kwargs`` is a face not worn now (#5403).

        The one gate every persona-id-taking action goes through: ``check_availability`` (so
        ``run()``, the persona menu and the availability reads all agree) and the round
        declaration path, which skips ``run()``.
        """
        from actions.target_resolution import persona_not_worn_refusal  # noqa: PLC0415

        return persona_not_worn_refusal(actor, kwargs, self.persona_target_kwargs)

    def is_applicable(self, actor: ObjectDB, *, kwargs: dict[str, Any]) -> bool:
        """Whether this action is meaningful for bound inputs, separately from permission."""
        return True

    def check_availability(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict[str, Any] | None = None,
        *,
        pending_inputs: frozenset[str] = frozenset(),
    ) -> ActionAvailability:
        """Evaluate all prerequisites. Return availability with reasons.

        Args:
            actor: The character who would perform the action.
            target: Optional target of the action.
            context: Optional situational context (combat, scene, etc.).
            pending_inputs: Declared, genuinely missing inputs for read checks only.
                Availability with pending inputs does not authorize execution.
        """
        kwargs = (context or {}).get("kwargs", {})
        not_worn = self.persona_not_worn_refusal(actor, kwargs)
        if not_worn is not None:
            # Alone: any other reason would tell the asker something about who stands there.
            return ActionAvailability(action_key=self.key, available=False, reasons=[not_worn])
        if not pending_inputs.issubset(self.required_input_names):
            message = "Pending inputs must be declared by the action."
            raise ValueError(message)
        if pending_inputs.intersection(kwargs):
            message = "Pending inputs must be absent from bound kwargs."
            raise ValueError(message)
        failures = []
        # #2287 — ghost interlude: dead actors are whitelisted to spectator
        # verbs (bounded emit/pose + the off-ramp actions). A central
        # whitelist beats auditing every IC action for a dead-gate.
        dead_reason = self._dead_gate_reason(actor)
        if dead_reason:
            failures.append(dead_reason)
        else:
            # #3412 — the offscreen-act gate: only consulted once the dead
            # gate above has already passed, so a dead actor's refusal text
            # for a non-whitelisted key stays byte-identical to the dead gate
            # alone (no second reason appended to the same failure list).
            offscreen_reason = self._offscreen_gate_reason(actor)
            if offscreen_reason:
                failures.append(offscreen_reason)
        for prereq in self.get_prerequisites():
            if prereq.required_input_names.intersection(pending_inputs):
                continue
            met, reason = prereq.is_met(actor, target, context)
            if not met:
                failures.append(reason)
        return ActionAvailability(
            action_key=self.key,
            available=len(failures) == 0,
            reasons=failures,
        )

    def _charge_costs(self, actor: ObjectDB) -> ActionResult | None:
        """Charge the action's declarative AP + fatigue cost (#1154).

        Returns a failure ``ActionResult`` when the actor cannot afford the AP cost
        (the action then does not execute); otherwise charges and returns ``None``.
        Fatigue is uncapped, so it always applies once the AP cost is paid.
        """
        if self.ap_cost > 0:
            from world.action_points.models import ActionPointPool  # noqa: PLC0415

            pool = ActionPointPool.get_or_create_for_character(actor)
            if pool is None or not pool.spend(self.ap_cost):
                return ActionResult(
                    success=False,
                    message="You don't have enough action points for that.",
                )
        if self.fatigue_cost > 0 and self.fatigue_category is not None:
            from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

            from world.fatigue.constants import EffortLevel  # noqa: PLC0415
            from world.fatigue.services import apply_fatigue  # noqa: PLC0415

            try:
                sheet = actor.sheet_data
            except (AttributeError, ObjectDoesNotExist):
                sheet = None
            if sheet is not None:
                apply_fatigue(sheet, self.fatigue_category, self.fatigue_cost, EffortLevel.MEDIUM)
        return None

    def _emit_result(
        self,
        actor: ObjectDB | None,
        context: ActionContext,
        result: ActionResult,
    ) -> ActionResult:
        """Emit ACTION_RESULT for a concluded attempt and return ``result`` (#3418).

        Fires for successes and failed attempts alike; the intent-cancel path
        returns before reaching any caller of this. ``message`` is coerced to
        "" so authored comparison filters never receive None.
        """
        if actor is None:
            return result
        from flows.constants import EventName  # noqa: PLC0415
        from flows.emit import emit_event  # noqa: PLC0415
        from flows.events.payloads import ActionResultPayload  # noqa: PLC0415

        payload = ActionResultPayload(
            actor=actor,
            action_key=self.key,
            target=character_of(context.kwargs.get("target")),
            success=result.success,
            message=result.message or "",
        )
        emit_event(EventName.ACTION_RESULT, payload, location=actor.location)
        return result

    def _dead_gate_reason(self, actor: ObjectDB | None) -> str:
        """Refusal reason for dead actors on non-whitelisted actions (#2287).

        Empty string when the action is allowed (alive actor, whitelisted key,
        no sheet, or an account-authorized call with ``actor is None``).
        """
        if actor is None:
            return ""
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from actions.constants import DEAD_ALLOWED_ACTION_KEYS  # noqa: PLC0415
        from world.vitals.services import is_dead  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ""
        if is_dead(sheet) and self.key not in DEAD_ALLOWED_ACTION_KEYS:
            return "The dead cannot do that."
        return ""

    def _offscreen_gate_reason(self, actor: ObjectDB | None) -> str:
        """Refusal/routing reason for a degraded-lifecycle actor's offscreen acts (#3412).

        Only consulted from ``check_availability`` when the dead gate above
        did not already refuse — DEAD is a disposition inside the offscreen
        gate too, but the global dead-gate check stays authoritative and
        byte-identical for every key (offscreen or not). Empty string means
        ALLOWED; both ROUTED and BLOCKED are refusals this slice (#3412 —
        ROUTED has no delivery mechanics yet, only world-voice prose).
        """
        if actor is None:
            return ""
        from actions.constants import OffscreenActState  # noqa: PLC0415
        from actions.offscreen_gate import offscreen_act_state  # noqa: PLC0415
        from actions.prerequisites import resolve_actor_sheet  # noqa: PLC0415

        sheet = resolve_actor_sheet(actor)
        result = offscreen_act_state(sheet, self.key)
        if result.state == OffscreenActState.ALLOWED:
            return ""
        return result.reason or ""

    def _apply_enhancements(
        self,
        context: ActionContext,
        actor: ObjectDB | None,
        enhancements: list[ActionEnhancement] | None,
    ) -> None:
        """Apply the player's chosen enhancements, then the involuntary ones.

        Involuntary enhancements are character-scoped, so there are none to
        apply when there is no actor (an account-authorized event action).
        """
        from actions.enhancements import get_involuntary_enhancements  # noqa: PLC0415

        for enh in enhancements or []:
            enh.apply(context)
        if actor is None:
            return
        for enh in get_involuntary_enhancements(self.key, actor):
            enh.apply(context)

    def _emit_intent(self, context: ActionContext, actor: ObjectDB | None) -> ActionResult | None:
        """Emit ACTION_INTENT and return a refusal result if a flow cancelled it.

        Intent fires BEFORE the prerequisite gate (#3418): it means "the actor
        wants to do this" and fires even when they can't, so a cancelling flow
        refuses the attempt before anything is charged. Account-authorized calls
        (actor is None) have no scene context and emit nothing.

        A flow may also redirect the action by rewriting ``intent.target``; the
        redirect is written back into kwargs so prerequisites and execute() see
        it (the movement-redirect pattern, ADR-0242). ``context.target`` is
        deliberately left as-dispatched.
        """
        if actor is None:
            return None
        from flows.constants import EventName  # noqa: PLC0415
        from flows.emit import emit_event  # noqa: PLC0415
        from flows.events.payloads import ActionIntentPayload  # noqa: PLC0415

        # A person bound under ``target`` is read here as the character behind them.
        original_target = character_of(context.kwargs.get("target"))
        intent = ActionIntentPayload(actor=actor, action_key=self.key, target=original_target)
        stack = emit_event(EventName.ACTION_INTENT, intent, location=actor.location)
        if stack.was_cancelled():
            return ActionResult(
                success=False,
                message=intent.cancel_message or "Something prevents you.",
            )
        if intent.target is not original_target:
            context.kwargs["target"] = intent.target
        return None

    def _bind_inputs(self, context: ActionContext, actor: ObjectDB | None) -> ActionResult | None:
        """The one check of what the action was given, before the intent event (#5350).

        Returns the failed result carrying the shared refusal line, or None once each declared
        input is found and checked and ``context.kwargs`` holds the bound values. An action that
        declares nothing, and an account-authorized call with no actor, skip it. A flow that
        swaps the target during the intent event is not the actor's choice and is not refused.
        """
        if actor is None or not (self.inputs or self.needs):
            return None
        try:
            bound = bind_inputs(self, actor, context.kwargs)
        except InputRefused as refusal:
            return self._emit_result(
                actor, context, ActionResult(success=False, message=refusal.user_message)
            )
        context.kwargs.update(bound)
        return None

    def _execute_or_refuse(self, actor: ObjectDB | None, context: ActionContext) -> ActionResult:
        """``execute()``, where a refusal it raises reads as a failed result, not a traceback."""
        try:
            result = self.execute(actor, context=context, **context.kwargs)
        except (InteractionThreadError, UnreachableError) as error:
            # UnreachableError (#3787 Task 4) is the telnet sibling of the REST
            # submit_pose 400: create_interaction/record_interaction refuse a
            # tagged persona who cannot receive the row before anything is
            # written. str(error) is the player-facing detail; venue_hint is
            # the actionable half (spec decision 4) -- the REST refusal ships
            # it as a separate `hint` field, so append it here to give telnet
            # the same direction (#3787 Task 8). Guarded against duplication:
            # a caller that omits `message` gets venue_hint back as str(error)
            # too, so only append when the two actually differ.
            message = str(error)
            hint = error.venue_hint
            if hint and hint != message:
                message = f"{message} {hint}"
            result = ActionResult(success=False, message=message)
        except ModifierConfigError:
            # An authored row the act reads is missing or lies past the level ladder (#5350).
            # Staff read why in the log; the player is told, in the shared line, that it
            # cannot be done now. Nothing leaves the action as a traceback.
            logger.exception(
                "%s needs an authored row that is missing, running for %s", self.key, actor
            )
            refusal = InputRefused(TARGET_UNAVAILABLE_MESSAGE, RefusalReason.NOT_SET_UP)
            result = ActionResult(success=False, message=refusal.user_message)
        return result

    def run(
        self,
        actor: ObjectDB | None,
        enhancements: list[ActionEnhancement] | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Full lifecycle: build context -> apply enhancements -> execute -> post-effects.

        This is the primary entry point. Both commands (telnet) and the
        web action dispatcher call this method.

        This reads as one straight-line lifecycle on purpose — enhancements,
        intent event, prerequisites, costs, execute, result event, in that
        order — and the sequence should stay visible here. The two steps that
        have their own internal branching (`_apply_enhancements`,
        `_emit_intent`) are named rather than inlined; the rest are gates that
        belong in the line.

        ``actor`` is the character performing the action and may be ``None``
        for **account-authorized** actions that need no character context —
        e.g. a staffer or scene-GM managing an event they do not own (the
        host/GM/staff gate is account-based, mirroring the DRF permission
        classes). When ``actor`` is ``None`` the character-scoped machinery
        (scene-state init, involuntary enhancements) is skipped: those are
        character-scoped and have nothing to apply to an account-only caller.
        Character-acting actions (create/respond) always supply an actor.

        Args:
            actor: The character performing the action, or ``None`` for
                account-authorized actions with no character context.
            enhancements: Voluntary enhancements chosen by the player.
            **kwargs: Action-specific parameters (target, text, etc.).

        Returns:
            Structured result of the action.
        """
        from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415

        # Build context
        sdm = SceneDataManager()
        if actor is not None:
            sdm.initialize_state_for_object(actor)
        context = ActionContext(
            action=self,
            actor=actor,
            target=kwargs.get("target"),
            kwargs=kwargs,
            scene_data=sdm,
        )

        self._apply_enhancements(context, actor, enhancements)

        # The inputs are checked first, then the intent event fires (#5350).
        early_refusal = self._bind_inputs(context, actor) or self._emit_intent(context, actor)
        if early_refusal is not None:
            return early_refusal

        # Enforce prerequisites against the final (post-enhancement) kwargs.
        # run() is the single telnet+web chokepoint; prerequisites read kwargs
        # via the context dict (so they can see a second target). Account-
        # authorized actions (actor is None) have no character-scoped
        # prerequisites, so skip the gate for them.
        if actor is not None:
            availability = self.check_availability(
                actor,
                target=character_of(context.kwargs.get("target")),
                context={"kwargs": context.kwargs, "scene_data": sdm},
                pending_inputs=frozenset(),
            )
            if not availability.available:
                return self._emit_result(
                    actor,
                    context,
                    ActionResult(
                        success=False,
                        message="; ".join(availability.reasons) or "You can't do that right now.",
                    ),
                )

        # Charge the action's declarative AP + fatigue cost before executing (#1154).
        # Account-authorized actions have no AP/fatigue cost and no actor to
        # charge against; skip for them.
        if actor is not None:
            cost_failure = self._charge_costs(actor)
            if cost_failure is not None:
                return self._emit_result(actor, context, cost_failure)

        # Execute with potentially modified kwargs
        context.result = self._execute_or_refuse(actor, context)

        # Run post-effects
        for effect in context.post_effects:
            effect(context)

        return self._emit_result(actor, context, context.result)
