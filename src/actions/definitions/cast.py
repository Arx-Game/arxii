"""CastTechniqueAction — SCENE_ADAPTIVE action for standalone technique casts.

Reached by the **telnet** ``cast``/``declare`` command (``commands.combat.CmdDeclareTechnique``)
via ``dispatch_player_action(SCENE_ADAPTIVE)``. The **web** standalone-cast endpoint
(``world.scenes.action_views.SceneActionRequestViewSet.cast``) does NOT route through this
action — it calls ``request_technique_cast`` directly. So telnet and web converge at the
``request_technique_cast`` **service**, not at ``action.run()``; this action's anti-spam,
pose-order, and soulfray-pending machinery is telnet-only today. The action:

1. Resolves the active scene, initiator persona, technique, and optional target.
2. Calls ``request_technique_cast``.
3. When ``get_soulfray_warning`` is non-None and ``confirm_soulfray_risk=False``,
   registers a ``PendingCast`` and returns a ``success=False`` result, with the warning in
   its data for the web, so the
   dispatcher does NOT record anti-spam or advance the pose-order quorum. The actor
   is prompted to ``accept soulfray`` or ``decline soulfray``.
4. On a resolved cast returns ``success=True``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.cast_inputs import CAST_INPUTS, cast_engine_kwargs
from actions.errors import TARGET_UNAVAILABLE_MESSAGE
from actions.inputs.kinds import InputKind
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.magic.models import Resonance, Technique
    from world.magic.types import SoulfrayWarning
    from world.magic.types.pull import CastPullDeclaration
    from world.scenes.models import Persona
    from world.scenes.types import CastResult
    from world.vitals.models import Wound


# The keys a combat cast's declaration reads from its kwargs (#5231). The declaration and the
# Soulfray pending cast both build from these, so a confirmed cast keeps every choice.
_COMBAT_DECLARATION_KEYS: tuple[str, ...] = (
    "focused_opponent_target_id",
    "focused_ally_target_id",
    "focused_wound_id",
    "volatile_object_target_id",
    "confirm_soulfray_risk",
    "fury_commitment_id",
    "fury_resonance_id",
    "position_params",
    "preferred_resonance_id",
)
# The keys that declare the cast's thread pull: telnet's built ``cast_pull`` and the web's raw
# ids. They are read at the combat door, never stored on the round's action.
_COMBAT_PULL_KEYS: tuple[str, ...] = (
    "cast_pull",
    "pull_tier",
    "pull_thread_ids",
    "pull_burn",
    "pull_payers",
)


def _combat_declaration_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The declaration kwargs of a combat cast: the effort level and each key it set."""
    declared: dict[str, Any] = {"effort_level": kwargs.get("effort_level", "medium")}
    for key in _COMBAT_DECLARATION_KEYS:
        value = kwargs.get(key)
        # An unset key, a False flag, a zero strain and an empty positions dict add nothing.
        if value is not None and value is not False and value not in (0, {}):
            declared[key] = value
    return declared


def _resolved_message(cast: CastResult) -> str:
    """The actor's own line for a cast that resolved now.

    Adds what her resonance check made the cast's pull and kindled power worth (#5308), and
    that an embattled ally's fight drew her in. The scene's outcome pose is read by everyone
    and carries neither.
    """
    from world.magic.services.resonance_checks import worth_clause  # noqa: PLC0415

    message = "Your technique resolves."
    technique_result = cast.result.technique_result if cast.result is not None else None
    worth = worth_clause(technique_result.worth_by_affinity) if technique_result else ""
    if worth:
        message = f"{message} {worth}"
    if cast.combat_seated:
        message = f"{message}\nYour cast reaches an embattled ally — you are drawn into the fight."
    return message


def _soulfray_prompt(warning: SoulfrayWarning) -> ActionResult:
    """The refusal a Soulfray warning makes: telnet's line, and the warning for the web.

    The web shows it and sends the cast again with ``confirm_soulfray_risk`` (#5403).
    """
    from actions.serializers import SoulfrayWarningSerializer  # noqa: PLC0415

    return ActionResult(
        success=False,
        message=(
            f"{warning.summary_text} "
            "Use |waccept soulfray|n to proceed or |wdecline soulfray|n to abort."
        ).lstrip(),
        data={"soulfray_warning": dict(SoulfrayWarningSerializer(warning).data)},
    )


def _drop_waiting_cast(sheet_pk: int, technique_id: int) -> None:
    """Forget the cast of ``technique_id`` waiting for ``accept soulfray``: it was confirmed."""
    from commands.pending_actions import peek_pending, pop_pending  # noqa: PLC0415

    pending = peek_pending(sheet_pk)
    if pending is not None and pending.technique_id == technique_id:
        pop_pending(sheet_pk)


@dataclass
class CastTechniqueAction(Action):
    """Standalone technique cast — resolves immediately or gates on soulfray consent.

    kwargs:
        technique_id: PK of the ``Technique`` to cast (required).
        target_persona_id: PK of the target ``Persona``, or ``None`` for self / room.
        confirm_soulfray_risk: When ``True`` the cast proceeds even if the caster has
            an active Soulfray stage. Defaults ``False`` so the first cast of a
            soulfray-afflicted character halts and prompts for consent.
        cast_openly: One-way waiver of the caster's style-imposed cast concealment
            for this cast (#2710) — never adds concealment to an overt style.
        **kwargs: Forwarded into ``PendingCast.kwargs`` for re-dispatch on accept.
    """

    key: str = "cast_technique"
    name: str = "Cast Technique"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    # What a cast takes: ``cast_inputs`` reads them into the engine's own kwargs.
    inputs: ClassVar[dict[str, InputKind]] = CAST_INPUTS

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Resolve or gate the cast the bound inputs ask for (see ``_cast``)."""
        engine, refusal = cast_engine_kwargs(kwargs)
        if refusal is not None:
            return refusal
        return self._cast(actor, context, **engine)

    def _cast(  # noqa: PLR0913
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        technique_id: int,
        target_persona_id: int | None = None,
        confirm_soulfray_risk: bool = False,
        cast_pull: CastPullDeclaration | None = None,
        use_base_form: bool = False,
        position_params: dict[str, int] | None = None,
        preferred_resonance_id: int | None = None,
        cast_openly: bool = False,
        focused_wound_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Resolve or gate the cast.

        Args:
            cast_pull: An optional ``CastPullDeclaration`` resolved by the
                telnet command (or passed directly).  When provided it is
                forwarded into ``request_technique_cast`` so the pull is
                charged and applied as part of the cast.  Rejected on hostile
                techniques (``request_technique_cast`` raises; we surface a
                clean failure).
            focused_wound_id: The wound a heal at the target is aimed at (#5436), as a fight
                declaration carries it. A wound named without a target, one that is not the
                target's, or one a heal cannot reach now is refused with the shared target
                lines, as a fight declaration refuses it.

        Returns:
            ``success=False`` when the soulfray gate fires (pending consent).
            ``success=True`` when the cast resolves (or waits on the risk-gated hostile path),
            whatever the roll; ``data["sight_applied"]`` says whether it put a sight up on
            the caster (#5403).
        """
        from world.scenes.cast_services import request_technique_cast  # noqa: PLC0415
        from world.scenes.known_faces import known_persona  # noqa: PLC0415
        from world.scenes.models import Scene  # noqa: PLC0415
        from world.scenes.services import persona_for_character  # noqa: PLC0415

        # deliberately includes battle-backed scenes: a standalone cast made while
        # standing in a staged/active battle should log against the battle's own
        # scene, not silently miss it and fall through to some other room scene (#2010
        # review).
        scene = Scene.objects.filter(location_id=actor.db_location_id, is_active=True).first()
        if scene is None:
            return ActionResult(success=False, message="There is no active scene here.")

        initiator = persona_for_character(actor)

        technique, technique_refusal = self._named_technique(technique_id)
        if technique is None:
            return ActionResult(success=False, message=technique_refusal)

        target: Persona | None = None
        if target_persona_id is not None:
            target = known_persona(target_persona_id)
            if target is None:
                return ActionResult(success=False, message="Target persona not found.")

        preferred_resonance, resonance_refusal = self._named_resonance(preferred_resonance_id)
        if resonance_refusal is not None:
            return ActionResult(success=False, message=resonance_refusal)

        from world.magic.exceptions import MagicError  # noqa: PLC0415

        chosen_wound, wound_refusal = self._named_wound(focused_wound_id, target)
        if wound_refusal is not None:
            return ActionResult(success=False, message=wound_refusal)
        try:
            cast = request_technique_cast(
                scene=scene,
                initiator_persona=initiator,
                target_persona=target,
                technique=technique,
                confirm_soulfray_risk=confirm_soulfray_risk,
                cast_pull=cast_pull,
                use_base_form=use_base_form,
                position_params=position_params,
                preferred_resonance=preferred_resonance,
                cast_openly=cast_openly,
                chosen_wound=chosen_wound,
            )
        except MagicError as exc:
            # Surface magic-layer failures (e.g. invalid/inert pull
            # declarations) as clean failure results; anything else propagates
            # so programming errors stay visible. user_message, never str(exc)
            # (exception detail must not reach players).
            return ActionResult(success=False, message=exc.user_message)

        if cast.soulfray_warning is not None and not confirm_soulfray_risk:
            from commands.pending_actions import PendingCast, register_pending  # noqa: PLC0415

            register_pending(
                actor.sheet_data.pk,  # type: ignore[union-attr]
                PendingCast(
                    technique_id=technique_id,
                    target_persona_id=target_persona_id,
                    # Every choice the player made rides along: a confirmed cast is the
                    # cast she asked for, in the resonance and form she named.
                    kwargs={
                        "position_params": position_params,
                        "preferred_resonance_id": preferred_resonance_id,
                        "use_base_form": use_base_form,
                        "cast_openly": cast_openly,
                        "focused_wound_id": focused_wound_id,
                        # A pull declared with the cast was not charged (the cast stopped
                        # before it); the confirmed cast carries it, as the combat
                        # path's replay carries the pull's own kwargs.
                        **({"cast_pull": cast_pull} if cast_pull is not None else {}),
                        **kwargs,
                    },
                ),
            )
            return _soulfray_prompt(cast.soulfray_warning)

        if confirm_soulfray_risk:
            _drop_waiting_cast(actor.sheet_data.pk, technique_id)  # type: ignore[union-attr]
        message = _resolved_message(cast)
        sight_applied = cast.result is not None and cast.result.sight_applied
        return ActionResult(success=True, message=message, data={"sight_applied": sight_applied})

    def web_refusal(self, actor: ObjectDB, kwargs: dict[str, Any]) -> str | None:
        """Refuse a face not worn now, and a wound number sent at a face the caster has not
        seen through (#5403).

        Accepting it, or refusing it differently, would say whose wound it is. The answer is
        the one a number naming nobody's wound gets.
        """
        from actions.constants import CANNOT_SEE_THEM_MESSAGE  # noqa: PLC0415
        from actions.errors import ActionDispatchError  # noqa: PLC0415
        from actions.kwarg_parsing import id_kwarg  # noqa: PLC0415
        from actions.target_resolution import (  # noqa: PLC0415
            character_for_web_ref,
            persona_answers_for,
        )
        from world.scenes.known_faces import known_persona  # noqa: PLC0415

        sent = kwargs.get("target_persona_id")
        if sent is not None and not persona_answers_for(actor, sent):
            # A face not worn now is answered as it is everywhere: the one look refusal line.
            return CANNOT_SEE_THEM_MESSAGE
        persona = known_persona(id_kwarg(sent))
        if kwargs.get("focused_wound_id") is None or persona is None:
            return None
        if character_for_web_ref(actor, object_id=persona.character_sheet_id) is not None:
            return None
        return ActionDispatchError(ActionDispatchError.TARGET_INVALID).user_message

    @staticmethod
    def _named_technique(technique_id: int) -> tuple[Technique | None, str | None]:
        """The technique being cast, or None and why it cannot be.

        One that staff have not given a cast template has no roll to make.
        """
        from world.magic.models import Technique  # noqa: PLC0415

        technique = Technique.objects.filter(pk=technique_id).first()
        if technique is None:
            return None, "Technique not found."
        if technique.action_template_id is None:
            return None, TARGET_UNAVAILABLE_MESSAGE
        return technique, None

    @staticmethod
    def _named_resonance(
        preferred_resonance_id: int | None,
    ) -> tuple[Resonance | None, str | None]:
        """The resonance a cast names, and the line refusing it (None when none).

        #1619: when the character holds several GIFT threads at different resonances, this
        lets the player choose which variant to manifest.
        """
        from world.magic.models import Resonance  # noqa: PLC0415

        if preferred_resonance_id is None:
            return None, None
        resonance = Resonance.objects.filter(pk=preferred_resonance_id).first()
        if resonance is None:
            return None, "Resonance not found."
        return resonance, None

    @staticmethod
    def _named_wound(
        focused_wound_id: int | None, target: Persona | None
    ) -> tuple[Wound | None, str | None]:
        """The wound a cast names, and the shared target line refusing it (None when none).

        No wound named is ``(None, None)``. A wound named without a target, one that does not
        exist or is not the target's, or one a heal cannot reach now is refused by the same
        codes a fight declaration refuses it with.
        """
        from actions.errors import ActionDispatchError  # noqa: PLC0415
        from world.vitals.models import Wound  # noqa: PLC0415
        from world.vitals.wounds import wound_aim_refusal  # noqa: PLC0415

        if focused_wound_id is None:
            return None, None
        wound = Wound.objects.filter(pk=focused_wound_id).first()
        if target is None:
            code: str | None = ActionDispatchError.TARGET_MISSING
        elif wound is None:
            code = ActionDispatchError.TARGET_INVALID
        else:
            code = wound_aim_refusal(wound, target.character_sheet_id)
        if code is not None:
            return None, ActionDispatchError(code).user_message
        return wound, None

    def round_declaration(
        self,
        ctx: Any,
        **kwargs: Any,
    ) -> tuple[Any, dict[str, Any]] | ActionResult | None:
        """Declare into a COMBAT round when inside a CombatRoundContext, else None.

        When a ``cast_pull`` (a ``CastPullDeclaration``) is present and the context is
        a ``CombatRoundContext``, the pull is committed immediately at declaration time
        via ``spend_resonance_for_pull`` so the combat read-path
        (``pull_roll_points``, and the level terms a pull gives the damage) can apply the
        bonus during round resolution.

        The one-pull-per-round cap is enforced by the ``(participant, round_number)``
        unique constraint on ``CombatPull``.  A duplicate attempt raises
        ``ActionDispatchError(PULL_ALREADY_COMMITTED)`` so the dispatcher surfaces a
        clean "already pulled" message rather than propagating an ``IntegrityError``.

        ``cast_pull`` is intentionally NOT forwarded into ``decl_kwargs`` — combat pulls
        come from the ``CombatPull`` read-path, not from the declaration kwargs, to avoid
        double-charging. The paid pull rides ``PAID_PULL_KEY`` instead, so its place
        resist rolls only once the declaration is accepted (#3771).

        **Soulfray gate:** when the caster has an active Soulfray stage and
        ``confirm_soulfray_risk`` is falsy, a ``PendingCast`` carrying all the combat
        declaration kwargs is registered and an ``ActionResult(success=False)`` is
        returned so the dispatcher short-circuits without recording a declaration or
        charging the pull.  Accepting the offer re-dispatches with
        ``confirm_soulfray_risk=True``, which skips this gate and proceeds normally.
        """
        from actions.constants import ActionBackend, CombatActionSlot  # noqa: PLC0415
        from actions.types import ActionRef, PlayerAction  # noqa: PLC0415
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

        kwargs, refusal = cast_engine_kwargs(kwargs)
        if refusal is not None:
            return refusal
        technique_id = kwargs.pop("technique_id", None)
        if not isinstance(ctx, CombatRoundContext) or technique_id is None:
            return None

        # A named resonance the Gift's thread lacks is refused first: nothing is recorded,
        # charged or offered for a cast that cannot be declared (#5231). Then the Soulfray
        # gate, BEFORE committing the cast pull so no resonance/anima is charged for a
        # declaration the player then declines.
        gate = self._combat_resonance_refusal(
            ctx, technique_id, kwargs
        ) or self._combat_soulfray_gate(ctx, technique_id, kwargs)
        if gate is not None:
            return gate
        fury_refusal = self._combat_fury_cap_refusal(ctx, kwargs)
        if fury_refusal is not None:
            return fury_refusal

        # Commit an optional thread pull at declaration time.
        # resolve_pull_from_kwargs normalises both the telnet path (pre-built
        # CastPullDeclaration in kwargs["cast_pull"]) and the web path (raw IDs:
        # pull_tier / pull_thread_ids, of any resonances) into one optional declaration.
        from world.combat.pull_helpers import (  # noqa: PLC0415
            PAID_PULL_KEY,
            resolve_pull_from_kwargs,
        )

        sheet = ctx.participant.character_sheet
        cast_pull = resolve_pull_from_kwargs(sheet, kwargs)
        if cast_pull is not None:
            self._commit_combat_pull(cast_pull, ctx, technique_id, kwargs)

        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            technique_id=technique_id,
            action_slot=kwargs.get("action_slot", CombatActionSlot.FOCUSED),
        )
        pa = PlayerAction(
            backend=ActionBackend.COMBAT,
            display_name="Cast",
            ref=ref,
        )
        decl_kwargs = _combat_declaration_kwargs(kwargs)
        # cast_pull is deliberately excluded from decl_kwargs: the CombatPull read-path
        # supplies the bonus during resolution; forwarding it here would double-charge.
        if cast_pull is not None:
            decl_kwargs[PAID_PULL_KEY] = cast_pull
        return pa, decl_kwargs

    @staticmethod
    def _combat_resonance_refusal(
        ctx: Any, technique_id: int, kwargs: dict[str, Any]
    ) -> ActionResult | None:
        """Refuse a named cast resonance the Gift's thread holds no row for (#5231).

        The focused cast only: a passive names no resonance. Runs before the cast pull is
        committed and before the Soulfray gate, so a refused choice is never charged.
        """
        from actions.constants import CombatActionSlot  # noqa: PLC0415

        preferred_resonance_id = kwargs.get("preferred_resonance_id")
        if preferred_resonance_id is None:
            return None
        if kwargs.get("action_slot", CombatActionSlot.FOCUSED) != CombatActionSlot.FOCUSED:
            return None
        from world.combat.services.declarations.declaration_validation import (  # noqa: PLC0415
            DeclarationRefusedError,
        )
        from world.combat.services.declarations.declare_action import (  # noqa: PLC0415
            refuse_resonance_off_thread,
        )
        from world.magic.models import Resonance, Technique  # noqa: PLC0415

        try:
            resonance = Resonance.objects.get(pk=int(preferred_resonance_id))
        except (TypeError, ValueError, Resonance.DoesNotExist):
            return ActionResult(success=False, message="Resonance not found.")
        # The declaration's own refusal, run here so it comes before the pull is charged.
        try:
            refuse_resonance_off_thread(
                ctx.participant, Technique.objects.filter(pk=technique_id).first(), resonance
            )
        except DeclarationRefusedError as exc:
            # A fixed player-facing line (ResonanceNotOnGiftThread.user_message), never detail.
            return ActionResult(success=False, message=str(exc))
        return None

    @staticmethod
    def _combat_fury_cap_refusal(ctx: Any, kwargs: dict[str, Any]) -> ActionResult | None:
        """Refuse giving in to an unkindled resonance or deeper than its strength allows (#5124).

        Mirrors the scene serializer's ``_cap_fury_by_provocation`` with the same message,
        so the player learns it at declaration instead of finding a shallower tier (and
        no Berserk) at resolution. Nothing is recorded or charged.
        """
        fury_commitment_id = kwargs.get("fury_commitment_id")
        if fury_commitment_id is None:
            return None
        from world.magic.models import FuryTier, Resonance  # noqa: PLC0415
        from world.magic.services.fury import give_in_refusal  # noqa: PLC0415

        tier = FuryTier.objects.filter(pk=fury_commitment_id).first()
        if tier is None:
            return ActionResult(success=False, message="Unknown Fury tier.")
        fury_resonance_id = kwargs.get("fury_resonance_id")
        resonance = (
            Resonance.objects.filter(pk=fury_resonance_id).first()
            if fury_resonance_id is not None
            else None
        )
        refusal = give_in_refusal(ctx.participant.character_sheet, resonance, tier)
        if refusal is not None:
            return ActionResult(success=False, message=refusal)
        return None

    @staticmethod
    def _combat_soulfray_gate(
        ctx: Any,
        technique_id: int,
        kwargs: dict[str, Any],
    ) -> ActionResult | None:
        """Return an ActionResult (prompt) and register a PendingCast when the soulfray gate fires.

        Returns ``None`` when the gate does not fire (no warning, or already confirmed).
        Must be called BEFORE committing any cast pull so no currency is charged for a
        declaration the player then declines.
        """
        if kwargs.get("confirm_soulfray_risk"):
            _drop_waiting_cast(ctx.participant.character_sheet.pk, technique_id)
            return None

        from world.magic.models import Technique  # noqa: PLC0415
        from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415
        from world.magic.services.techniques import soulfray_warning_for_cast  # noqa: PLC0415

        character = ctx.participant.character_sheet.character
        technique = Technique.objects.filter(pk=technique_id).first()
        if technique is None:
            warning = get_soulfray_warning(character)
        else:
            # Priced as the charge will price it, so a cast that costs more anima than she has
            # names the stage its shortfall would leave her in (#5397).
            warning = soulfray_warning_for_cast(
                character,
                technique,
                lethal=ctx.participant.encounter.is_lethal,
            )
        if warning is None:
            return None

        from commands.pending_actions import PendingCast, register_pending  # noqa: PLC0415

        # The same keys the declaration reads, so a confirmed combat cast keeps its
        # positions, its resonance and its pull; they cannot drift apart (#5231).
        pending_kwargs = _combat_declaration_kwargs(kwargs)
        for _key in ("action_slot", *_COMBAT_PULL_KEYS):
            _value = kwargs.get(_key)
            if _value is not None:
                pending_kwargs[_key] = _value

        register_pending(
            ctx.participant.character_sheet.pk,
            PendingCast(
                technique_id=technique_id,
                target_persona_id=None,  # combat uses focused_*_target_id
                kwargs=pending_kwargs,
            ),
        )
        return _soulfray_prompt(warning)

    @staticmethod
    def _commit_combat_pull(
        cast_pull: CastPullDeclaration,
        ctx: Any,
        technique_id: int,
        kwargs: dict[str, Any],
    ) -> None:
        """Commit a thread pull as a ``CombatPull`` row at declaration time.

        Delegates to ``world.combat.pull_helpers.commit_combat_pull`` so the
        commit logic is shared with the clash-contribution path and is not
        duplicated here.

        Resolves the live focused target (opponent, else ally) from *kwargs* via
        ``resolve_focused_target_objectdb`` (#1831) and passes it through so
        ``court_regard_modulation`` can fire for COVENANT_ROLE pulls.

        Raises:
            ActionDispatchError(PULL_ALREADY_COMMITTED): When the unique constraint fires
                (duplicate pull in the same round).
            ActionDispatchError(PULL_INVALID): When ``spend_resonance_for_pull`` raises a
                ``MagicError`` (invalid pull declaration — e.g. thread not in action,
                insufficient balance).
        """
        from world.combat.constants import PullBurnAction  # noqa: PLC0415
        from world.combat.pull_helpers import commit_combat_pull  # noqa: PLC0415
        from world.combat.round_context import resolve_focused_target_objectdb  # noqa: PLC0415
        from world.magic.models import Technique  # noqa: PLC0415
        from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

        participant = ctx.participant
        encounter = participant.encounter
        target = resolve_focused_target_objectdb(encounter, kwargs)
        commit_combat_pull(
            cast_pull=cast_pull,
            participant=participant,
            encounter=encounter,
            technique_id=technique_id,
            burned_for=PullBurnAction.CAST,
            target=target,
            cast_check=resolve_cast_check(
                participant.character_sheet.character, Technique.objects.get(pk=technique_id)
            ),
            resist_now=False,
        )


# Below this many reachable forms, the bare-``cast`` listing says nothing about them (#2901):
# naming a single option is no help, and the list is already dense.
_MIN_FORMS_WORTH_LISTING = 2


def _surroundings_lines(actor: ObjectDB, technique: Technique) -> list[str]:
    """#5018: the cast's cost here and its surroundings lines, as the web card shows."""
    from actions.player_interface import _cast_preview  # noqa: PLC0415
    from world.magic.types.substance import SurroundingsKind  # noqa: PLC0415

    preview = _cast_preview(actor, technique, lethal=True)
    if not preview.surroundings:
        return []
    lines = [f"Cost here: {preview.effective_anima_cost} anima"]
    for line in preview.surroundings:
        if line.kind == SurroundingsKind.SOURCE:
            amount = f" {line.amount}"
        elif line.kind == SurroundingsKind.POWER:
            amount = f" {line.amount:+d} power"
        else:
            amount = ""
        detail = f": {line.detail}" if line.detail else ""
        lines.append(f"{line.text}{detail}{amount}")
    return lines


def castable_listing(actor: ObjectDB) -> list[str]:
    """Lines for the bare-``cast`` listing: every castable technique and what it does."""
    from world.magic.services.substance import substance_gift_ids  # noqa: PLC0415
    from world.magic.services.technique_forms import (  # noqa: PLC0415
        available_technique_forms,
    )
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        hold_display_name,
    )
    from world.scenes.cast_services import (  # noqa: PLC0415
        castable_technique_links_for_sheet,
    )

    sheet = actor.sheet_data
    # The links rather than the bare techniques: the form list needs them to
    # spot a role-granted technique (#2901), and this way it is one fetch.
    links = {ct.technique_id: ct for ct in castable_technique_links_for_sheet(sheet.pk)}
    if not links:
        return ["You know no techniques you can cast."]
    lines = ["|wYou can cast:|n"]
    # #5018: only her gift's techniques read the room; the rest cost nothing extra here.
    substance_gifts = substance_gift_ids(actor)
    for link in links.values():
        technique = link.technique
        # #4099: the player's own name, with the catalog name alongside it so
        # the player always sees what to type — the catalog name stays the
        # only lookup key.
        shown = hold_display_name(link, fallback=technique.name)
        label = shown if shown == technique.name else f"{shown} ({technique.name})"
        lines.append(f"  |w{label}|n")
        lines.append(f"    {technique.cached_effect_summary['summary']}")
        if link.custom_description:
            lines.append(f"    {link.custom_description}")
        elif technique.description:
            lines.append(f"    {technique.description}")
        forms_line = _forms_line(
            available_technique_forms(actor, technique, character_technique=link, sheet=sheet)
        )
        if forms_line:
            lines.append(f"    {forms_line}")
        if technique.gift_id in substance_gifts:
            lines.extend(f"    {line}" for line in _surroundings_lines(actor, technique))
    lines.append("")
    lines.append("Use |wcast <technique> [at <target>]|n to work one.")
    return lines


def _forms_line(forms: list) -> str:
    """One compact line naming the caster's alternate forms, or ``""`` (#2901).

    The cast list is already dense, so this is an affordance rather than a
    catalogue: enough to reveal that ``/base`` and ``variant=<resonance>``
    exist and what they are called. The sheet carries the full block,
    including forms not yet unlocked.

    Silent when only the base form is reachable, since naming one option is
    no help.
    """
    unlocked = [form for form in forms if not form["is_locked"]]
    if len(unlocked) < _MIN_FORMS_WORTH_LISTING:
        return ""
    parts = []
    for form in unlocked:
        label = "base" if form["variant_id"] is None else f"{form['resonance_name']}"
        if form["variant_id"] is not None:
            label = f"{label} ({form['name']})"
        parts.append(f"{label} (default)" if form["is_default"] else label)
    return "Forms: " + " | ".join(parts)


@dataclass
class ListCastableAction(Action):
    """List everything the caster can cast, with what each one does.

    The telnet face of the web castable-techniques list: both read
    ``castable_technique_links_for_sheet``.
    """

    key: str = "cast_list"
    name: str = "Castable Techniques"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return ActionResult(success=True, message="\n".join(castable_listing(actor)))
