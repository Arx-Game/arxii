"""Scene check invocation: player self-checks, GM calls, and the proposal pipeline (#3295).

Governing invariant (Tehom, 2026-08-21 -- restates #2118's RATIFIED firewall): every
check anyone rolls in a scene is an authored ``CheckType`` from the catalog, at a
``DifficultyChoice`` band -- never a freeform stat/skill/difficulty invention. None of
the actions here select, compose, or fire a ``ConsequenceOutcome``/consequence pool;
each only resolves a catalog reference + band (via ``world.checks.catalog_invocation``,
the same shared core the SENIOR ad-hoc ``InvokeCatalogCheckAction`` uses) and rolls it
through ``perform_check_with_modifiers``, so the roller's worn items, buffs, conditions,
distinctions and the scene's modifiers count as on any other check (#4629). "As-is" here
(#3314) always meant the catalog row at its band, never a roll without modifiers. When the
catalog lacks a fitting check, ``ProposeCheckAction``
routes a structured proposal to the staff inbox -- it never creates a live ``CheckType``
row.

Five actions:
- ``SceneSelfCheckAction`` -- any player, SELF-target only, broadcasts to the room.
- ``CallForCheckAction`` -- JUNIOR+ GM, names target(s), creates a room-visible
  ``CheckCall`` prompt.
- ``AnswerCheckCallAction`` / ``DeclineCheckCallAction`` -- a named target's one-tap
  answer/decline. Answering dispatches the SAME self-check core, bound to the call's
  own catalog ref + band (the target never picks their own).
- ``ProposeCheckAction`` -- anyone, routes a structured proposal to the staff inbox.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.db import transaction
from django.utils import timezone

from actions.base import Action
from actions.definitions.invoke_inputs import invocation_choice, invoke_inputs
from actions.definitions.row_inputs import RowByNumber
from actions.definitions.scene_check_inputs import CatalogCheck
from actions.inputs.kinds import Choice, InputKind, Record, Target, Text
from actions.inputs.shapes import RealPerson
from actions.prerequisites import (
    HasCharacterSheetPrerequisite,
    MinimumGMLevelPrerequisite,
    Prerequisite,
)
from actions.types import ActionContext, ActionResult, TargetType, character_of
from world.checks.constants import CheckCallTargetStatus
from world.checks.models import CheckCall
from world.gm.constants import GMLevel
from world.scenes.action_constants import DifficultyChoice
from world.scenes.constants import InteractionMode

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.models import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckCall, CheckType, Consequence
    from world.checks.types import CheckResult, ModifierBreakdown
    from world.quirks.types import CheckContext
    from world.scenes.models import Interaction
    from world.worship.types import InvocationRequest

_SELF_CHECK_HINT = "No such check. Try `check find <term>`."
_CALL_CHECK_HINT = "No such check. Try `check find <term>`."
MSG_NO_SHEET = "You have no character sheet."
MSG_NO_PENDING_CALL = "No check is waiting for your answer."


def _resolve_target_sheets(raw_targets: Any) -> list[CharacterSheet]:
    """Resolve a list of int pks / ObjectDBs (REST + telnet shapes) to CharacterSheets.

    Mirrors ``_resolve_gm_target`` (``gm_adjudication.py``)'s dual-shape handling but
    for a list: telnet always passes resolved ``ObjectDB``s; the REST dispatch path
    passes raw ints (#2163/#3070 note -- a list of numbers is not an input). Deduplicates by
    sheet pk and silently drops anything that doesn't resolve to a sheeted character.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    if raw_targets is None:
        return []
    if not isinstance(raw_targets, (list, tuple)):
        raw_targets = [raw_targets]

    sheets: list[CharacterSheet] = []
    seen_pks: set[int] = set()
    for raw in raw_targets:
        obj = raw if isinstance(raw, ObjectDB) else ObjectDB.objects.filter(pk=raw).first()
        if obj is None:
            continue
        sheet = obj.character_sheet
        if sheet is None or sheet.pk in seen_pks:
            continue
        seen_pks.add(sheet.pk)
        sheets.append(sheet)
    return sheets


def _invocation_from_kwargs(
    actor_sheet: CharacterSheet, kwargs: dict[str, Any]
) -> InvocationRequest | ActionResult | None:
    """A Call on favor choice from the action's kwargs (#4333), checked.

    ``invoke_being_id`` (a ``WorshippedBeing`` pk) and an optional
    ``invoke_line``. Returns None when no being was chosen, or a failed
    ``ActionResult`` carrying the player-facing reason it was refused.
    """
    from world.worship.exceptions import FavorInvocationRefused  # noqa: PLC0415
    from world.worship.invocation_services import (  # noqa: PLC0415
        MSG_NO_SUCH_BEING,
        resolve_invocation_choice,
    )
    from world.worship.types import InvocationChoice  # noqa: PLC0415

    raw = kwargs.get("invoke_being_id")
    if raw in (None, ""):
        return None
    try:
        being_id = int(raw)
    except (TypeError, ValueError):
        return ActionResult(success=False, message=MSG_NO_SUCH_BEING)
    choice = InvocationChoice(being_id=being_id, player_line=str(kwargs.get("invoke_line") or ""))
    try:
        return resolve_invocation_choice(actor_sheet, choice)
    except FavorInvocationRefused as exc:
        return ActionResult(success=False, message=exc.user_message)


def check_context_from_kwargs(
    actor_sheet: CharacterSheet, kwargs: dict[str, Any]
) -> CheckContext | ActionResult | None:
    """What the roller adds to this roll from the action's kwargs (#5381), checked.

    ``tag_goal_id`` and ``tag_quirk_id`` name the goal and the like or struggle the roll is
    about, and ``spend_reverie`` spends a reverie on it: the three fields every roll path
    names the same way. Returns None when the roll carries none of them, or a failed
    ``ActionResult`` carrying the reason an entry was refused.
    """
    from actions.kwarg_parsing import truthy_kwarg  # noqa: PLC0415
    from world.quirks.check_context import (  # noqa: PLC0415
        SPEND_REVERIE_FIELD,
        TAG_GOAL_FIELD,
        TAG_QUIRK_FIELD,
        check_context_from_ids,
    )
    from world.quirks.types import QuirkError  # noqa: PLC0415

    try:
        return check_context_from_ids(
            actor_sheet,
            goal_id=kwargs.get(TAG_GOAL_FIELD),
            quirk_id=kwargs.get(TAG_QUIRK_FIELD),
            spend_reverie=truthy_kwarg(kwargs.get(SPEND_REVERIE_FIELD)),
        )
    except QuirkError as exc:
        return ActionResult(success=False, message=exc.user_message)


def _echo_to_telnet_bystanders(
    actor: ObjectDB, text: str, *, skip_ids: frozenset[int] = frozenset()
) -> None:
    """Send a room line to the non-web sessions of everyone else in the room.

    ``record_interaction`` pushes to the web only; the roller already gets the
    line as their result message, so they are skipped here, as is anyone in
    ``skip_ids`` (a check call's targets, who are told directly).
    """
    from world.scenes.interaction_services import non_web_sessions  # noqa: PLC0415

    location = actor.location
    if location is None:
        return
    for obj in location.contents:
        if obj.pk == actor.pk or obj.pk in skip_ids:
            continue
        sessions = non_web_sessions(obj)
        if sessions:
            obj.msg(text, session=sessions)


def roll_recorder(  # noqa: PLR0913 - one keyword per part of a stored roll
    character_sheet: CharacterSheet,
    result: CheckResult,
    *,
    breakdown: ModifierBreakdown | None = None,
    pool: ConsequencePool | None = None,
    selected_consequence: Consequence | None = None,
    check_type: CheckType | None = None,
) -> Callable[[Interaction], None]:
    """An ``on_created`` callback that records ``result`` against the Interaction it is given.

    Wraps ``record_consequence_outcome``: one ``ConsequenceOutcome`` carrying the roll's
    modifier breakdown and its result, linked through ``action_interaction`` to the outcome
    line the roll printed. A self-check has no pool and no selected consequence; a
    challenge roll passes its own pool, selected consequence, gathered ``breakdown`` and
    ``check_type``. ``breakdown`` defaults to the one the result carries.
    """

    def record(interaction: Interaction) -> None:
        from world.checks.services import record_consequence_outcome  # noqa: PLC0415
        from world.checks.types import ModifierBreakdown as EmptyBreakdown  # noqa: PLC0415

        used = breakdown
        if used is None:
            used = result.breakdown or EmptyBreakdown()
        record_consequence_outcome(
            character_sheet=character_sheet,
            check_type=check_type or result.check_type,
            pool=pool,
            selected_consequence=selected_consequence,
            breakdown=used,
            action_interaction=interaction,
            summary=interaction.content,
            check_result=result,
        )

    return record


def _tell_check_targets(
    call: CheckCall, target_sheets: list[CharacterSheet], narrations: dict[int, str]
) -> None:
    """Tell each called character on telnet their own call line and the two replies to type.

    ``narrations`` maps a target's sheet pk to the call line graded for that target.
    ``record_interaction`` reaches the web only, and the narration carries no
    call id, so until #3657's journey asked a telnet target was never prompted
    and could not have answered (the same gap the org and event invites had). A web
    session reads the call's row and its prompt card instead, so it is sent no text.
    """
    from world.scenes.interaction_services import non_web_sessions  # noqa: PLC0415

    for sheet in target_sheets:
        sessions = non_web_sessions(sheet.character)
        if sessions:
            sheet.character.msg(
                f"{narrations[sheet.pk]} Type 'check answer {call.pk}' to roll or "
                f"'check decline {call.pk}' to refuse.",
                session=sessions,
            )


def _perform_and_broadcast_self_check(  # noqa: PLR0913 - the roll and what rides on it
    actor: ObjectDB,
    actor_sheet: CharacterSheet,
    check_type: CheckType,
    band: str,
    invocation: InvocationRequest | None = None,
    check_context: CheckContext | None = None,
) -> ActionResult:
    """Roll the check with every modifier and broadcast the roll's text line to the room.

    Shared by ``SceneSelfCheckAction`` and ``AnswerCheckCallAction`` -- the one place
    a catalog check actually rolls and reaches the scene feed. Attributes the
    broadcast to the roller's own currently-presenting persona (never
    ``actor.key``/the raw character name -- OUTCOME-mode interactions render with no
    payload-persona name at all, so the label MUST be embedded in the content, and it
    must be the presenting face to honor the #981 alt-leak rule).

    The roll's difficulty is the GM word's gap from the scene's level (``scene_level``). The
    line is ``result_text``, and the roll is recorded against the Interaction that carries it.

    ``invocation`` (#4333): a Call on favor rolls first; its lines reach the room
    and its bonus is added to this check. The roller's result message carries
    their own line (for a secret faith the room line omits it) and the bonus.

    The roll gathers the roller's modifiers through ``perform_check_with_modifiers``
    with the room's active scene (#4629), the same seam every other check uses; the
    favor bonus rides on top as ``extra_modifiers``.

    ``check_context`` (#5381): the goal and the like or struggle the roller says this roll
    is about, and a reverie spent on it. It is opened after the favor and immediately
    before the roll, so a refused invocation costs nothing, and settled once the roll is
    recorded against its Interaction. None rolls exactly as before.
    """
    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.checks.text import result_text  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_room_roll  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        get_active_scene,
        record_interaction,
    )
    from world.scenes.level_services import scene_level  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    persona = active_persona_for_sheet(actor_sheet)
    scene = get_active_scene(actor.location)
    favor_lines: list[str] = []
    favor_bonus = 0
    if invocation is not None:
        from world.scenes.favor_invocation import (  # noqa: PLC0415
            broadcast_invocation,
            invocation_private_lines,
        )
        from world.worship.exceptions import FavorInvocationRefused  # noqa: PLC0415
        from world.worship.invocation_services import invoke_favor  # noqa: PLC0415

        try:
            outcome = invoke_favor(
                actor_sheet,
                invocation.being,
                actor_name=persona.name,
                player_line=invocation.player_line,
                scene=scene,
            )
        except FavorInvocationRefused as exc:
            return ActionResult(success=False, message=exc.user_message)
        broadcast_invocation(outcome, persona=persona, scene=scene, location=actor.location)
        favor_bonus = outcome.bonus
        favor_lines = invocation_private_lines(outcome)
    if check_context is None:
        result = perform_check_with_modifiers(
            actor,
            check_type,
            target_difficulty=gm_word_difficulty(band, scene_level(scene)),
            extra_modifiers=favor_bonus,
            scene=scene,
        )
        narration = result_text(result, who=persona.name)
        interaction = record_interaction(
            character=actor,
            content=narration,
            mode=InteractionMode.OUTCOME,
            persona=persona,
            on_created=roll_recorder(actor_sheet, result),
        )
        # No row came back: the scene is ephemeral, and the room still saw the roll.
        if interaction is None:
            kindle_room_roll(actor.location, result)
    else:
        from world.quirks.check_context import (  # noqa: PLC0415
            open_check_context,
            settle_check_context,
        )

        # One transaction from the reverie taken to the record written: a roll that
        # raises gives the reverie back.
        with transaction.atomic():
            opened = open_check_context(actor_sheet, check_context, check_type=check_type)
            result = perform_check_with_modifiers(
                actor,
                check_type,
                target_difficulty=gm_word_difficulty(band, scene_level(scene))
                + opened.difficulty_shift,
                extra_modifiers=favor_bonus + opened.extra_modifiers,
                scene=scene,
                outcome_lift=opened.outcome_lift,
            )
            narration = result_text(result, who=persona.name)
            interaction = record_interaction(
                character=actor,
                content=narration,
                mode=InteractionMode.OUTCOME,
                persona=persona,
                on_created=roll_recorder(actor_sheet, result),
            )
            # No row came back: the scene is ephemeral, and nothing of the roll is stored.
            settle_check_context(
                opened, result, interaction=interaction, ephemeral=interaction is None
            )
            if interaction is None:
                kindle_room_roll(actor.location, result)
    # On commit, after the invocation's own lines (also delivered on commit).
    transaction.on_commit(lambda: _echo_to_telnet_bystanders(actor, narration))
    return ActionResult(success=True, message="\n".join([*favor_lines, narration]))


@dataclass
class SceneSelfCheckAction(Action):
    """Any player rolls a catalog check on themselves, broadcast to the room (#3295).

    SELF-target only -- there is no ``target`` kwarg. Inputs are
    ``check_type_ref`` (pk-or-name, resolved via the shared catalog core) and a
    ``difficulty`` ``DifficultyChoice`` band -- the roller's own pick, echoed
    into the broadcast (theater, per Decision 2 -- no integers anywhere). The
    picker queryset includes the actor's own synthesized magic ``CheckType``
    (``owner_sheet`` set to their own sheet) but excludes every other
    character's, per ``catalog_queryset``'s existing scope.
    """

    key: str = "scene_self_check"
    name: str = "Roll a Check"
    icon: str = "dice"
    category: str = "checks"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.checks.catalog_invocation import (  # noqa: PLC0415
            resolve_band,
            resolve_check_type_ref,
        )

        actor_sheet = actor.character_sheet
        if actor_sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)

        resolved = resolve_check_type_ref(
            kwargs.get("check_type_ref"),
            owner_sheet=actor_sheet,
            not_found_hint=_SELF_CHECK_HINT,
        )
        if isinstance(resolved, ActionResult):
            return resolved
        check_type = resolved

        band_result = resolve_band(kwargs.get("difficulty"))
        if isinstance(band_result, ActionResult):
            return band_result
        band = band_result

        invocation = _invocation_from_kwargs(actor_sheet, kwargs)
        if isinstance(invocation, ActionResult):
            return invocation
        check_context = check_context_from_kwargs(actor_sheet, kwargs)
        if isinstance(check_context, ActionResult):
            return check_context
        return _perform_and_broadcast_self_check(
            actor, actor_sheet, check_type, band, invocation, check_context
        )


@dataclass
class CallForCheckAction(Action):
    """A JUNIOR+ GM calls for a catalog check from named target(s) (#3295).

    Creates a room-visible ``CheckCall`` prompt (one ``CheckCallTarget`` row per
    resolved target) and broadcasts the call itself to the scene. Never rolls
    anything and never selects a consequence pool -- answering is each target's
    own separate action (``AnswerCheckCallAction``); declining is simply not
    answering (no mechanical force). ``check_type_ref`` resolves against the
    staff-authored catalog only (no ``owner_sheet``) -- a GM cannot call for a
    target's private synthesized magic check.
    """

    unplaced_character_kwargs: ClassVar[frozenset[str]] = frozenset({"targets"})
    key: str = "call_for_check"
    name: str = "Call For a Check"
    icon: str = "megaphone"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.checks.catalog_invocation import (  # noqa: PLC0415
            resolve_band,
            resolve_check_type_ref,
        )
        from world.checks.gm_words import preview_check_call  # noqa: PLC0415
        from world.checks.models import CheckCall, CheckCallTarget  # noqa: PLC0415
        from world.checks.text import call_text  # noqa: PLC0415
        from world.scenes.interaction_services import (  # noqa: PLC0415
            get_active_scene,
            record_interaction,
        )
        from world.scenes.services import (  # noqa: PLC0415
            active_persona_for_sheet,
            persona_names_for_sheets,
        )

        actor_sheet = actor.character_sheet
        if actor_sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)

        resolved = resolve_check_type_ref(
            kwargs.get("check_type_ref"), not_found_hint=_CALL_CHECK_HINT
        )
        if isinstance(resolved, ActionResult):
            return resolved
        check_type = resolved

        band_result = resolve_band(kwargs.get("difficulty"))
        if isinstance(band_result, ActionResult):
            return band_result
        band = band_result

        target_sheets = _resolve_target_sheets(kwargs.get("targets"))
        if not target_sheets:
            return ActionResult(
                success=False, message="Name at least one target to call the check on."
            )

        scene = get_active_scene(actor.location)
        if scene is None:
            return ActionResult(
                success=False,
                message="You must be running an active scene to call for a check.",
            )

        caller_persona = active_persona_for_sheet(actor_sheet)

        with transaction.atomic():
            call = CheckCall.objects.create(
                scene=scene,
                caller_persona=caller_persona,
                check_type=check_type,
                band=band,
            )
            CheckCallTarget.objects.bulk_create(
                CheckCallTarget(call=call, target_sheet=sheet) for sheet in target_sheets
            )

        # One preview per target: each is graded at their own level.
        rollers = {
            roller.sheet_id: roller
            for roller in preview_check_call(check_type, band, scene, target_sheets).rollers
        }
        target_lines = {
            sheet.pk: call_text(
                check_type.public_name,
                rollers[sheet.pk].difficulty_word,
                rollers[sheet.pk].rank_gap,
                caller=caller_persona.name,
            )
            for sheet in target_sheets
        }
        # The room's line names who was called and carries no word: the words differ by target.
        names = persona_names_for_sheets(sheet.pk for sheet in target_sheets)
        narration = call_text(
            check_type.public_name,
            None,
            None,
            caller=caller_persona.name,
            targets=[names[sheet.pk] for sheet in target_sheets],
        )
        record_interaction(
            character=actor,
            content=narration,
            mode=InteractionMode.OUTCOME,
            persona=caller_persona,
        )
        _tell_check_targets(call, target_sheets, target_lines)
        target_ids = frozenset(sheet.character.pk for sheet in target_sheets)
        transaction.on_commit(
            lambda: _echo_to_telnet_bystanders(actor, narration, skip_ids=target_ids)
        )
        return ActionResult(success=True, message=narration, data={"call_id": call.pk})


@dataclass
class AnswerCheckCallAction(Action):
    """A named target answers a ``CheckCall`` with the one-tap bound roll (#3295).

    The target never picks their own check/band -- both come from the call.
    Marks the ``CheckCallTarget`` row ANSWERED exactly once (a second answer
    attempt finds no PENDING row and refuses).
    """

    key: str = "answer_check_call"
    name: str = "Answer Check Call"
    icon: str = "dice"
    category: str = "checks"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.checks.models import CheckCallTarget  # noqa: PLC0415

        actor_sheet = actor.character_sheet
        if actor_sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)

        target_row = (
            CheckCallTarget.objects.filter(
                call_id=kwargs.get("call_id"),
                target_sheet=actor_sheet,
                status=CheckCallTargetStatus.PENDING,
            )
            .select_related("call__check_type")
            .first()
        )
        if target_row is None:
            return ActionResult(success=False, message=MSG_NO_PENDING_CALL)

        invocation = _invocation_from_kwargs(actor_sheet, kwargs)
        if isinstance(invocation, ActionResult):
            return invocation
        check_context = check_context_from_kwargs(actor_sheet, kwargs)
        if isinstance(check_context, ActionResult):
            return check_context
        call = target_row.call
        result = _perform_and_broadcast_self_check(
            actor, actor_sheet, call.check_type, call.band, invocation, check_context
        )
        if not result.success:
            return result
        target_row.status = CheckCallTargetStatus.ANSWERED
        target_row.resolved_at = timezone.now()
        target_row.save(update_fields=["status", "resolved_at"])
        return result


@dataclass
class DeclineCheckCallAction(Action):
    """A named target declines a ``CheckCall`` -- not rolling, no mechanical force (#3295).

    Quiet by design: no room broadcast. The call stays visible to everyone else;
    this target simply stops being prompted.
    """

    key: str = "decline_check_call"
    name: str = "Decline Check Call"
    icon: str = "x"
    category: str = "checks"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.checks.models import CheckCallTarget  # noqa: PLC0415

        actor_sheet = actor.character_sheet
        if actor_sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)

        target_row = CheckCallTarget.objects.filter(
            call_id=kwargs.get("call_id"),
            target_sheet=actor_sheet,
            status=CheckCallTargetStatus.PENDING,
        ).first()
        if target_row is None:
            return ActionResult(success=False, message=MSG_NO_PENDING_CALL)

        target_row.status = CheckCallTargetStatus.DECLINED
        target_row.resolved_at = timezone.now()
        target_row.save(update_fields=["status", "resolved_at"])
        return ActionResult(success=True, message="You decline to roll.")


@dataclass
class ProposeCheckAction(Action):
    """Propose a new ``CheckType`` to staff -- never creates a live catalog row (#3295).

    The catalog-only ruling's escape valve (Tehom, 2026-08-21): when the
    catalog lacks a fitting check, propose one instead of inventing it on the
    spot. Structured columns only (name/intent/suggested traits/situation) --
    no JSON, no freeform stat+skill+difficulty. Routes to the staff inbox via
    ``world.player_submissions.services.submit_check_proposal``; adoption is a
    separate, manual staff act.
    """

    key: str = "propose_check_type"
    name: str = "Propose a Check"
    icon: str = "lightbulb"
    category: str = "checks"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from typeclasses.characters import Character  # noqa: PLC0415
        from world.player_submissions.services import submit_check_proposal  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        actor_sheet = actor.character_sheet
        if actor_sheet is None:
            return ActionResult(success=False, message=MSG_NO_SHEET)

        proposed_name = str(kwargs.get("proposed_name") or "").strip()
        intent = str(kwargs.get("intent") or "").strip()
        situation_text = str(kwargs.get("situation_text") or "").strip()
        suggested_traits_text = str(kwargs.get("suggested_traits_text") or "").strip()

        if not proposed_name or not intent or not situation_text:
            return ActionResult(
                success=False,
                message="A proposal needs a name, its intent, and the situation it serves.",
            )

        account = actor.active_account if isinstance(actor, Character) else None
        if account is None:
            return ActionResult(success=False, message="No player is playing this character.")

        persona = active_persona_for_sheet(actor_sheet)
        scene = get_active_scene(actor.location)

        submit_check_proposal(
            account,
            persona,
            proposed_name=proposed_name,
            intent=intent,
            situation_text=situation_text,
            suggested_traits_text=suggested_traits_text,
            scene=scene,
        )
        return ActionResult(success=True, message=f"Proposal for {proposed_name!r} sent to staff.")


# -- the telnet verbs of ``check`` (#5350) -----------------------------------------------------


def _pending_calls(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The check calls still waiting on the actor's answer."""
    return CheckCall.objects.filter(
        targets__target_sheet=actor.character_sheet,
        targets__status=CheckCallTargetStatus.PENDING,
    )


_PENDING_CALL = Record(RowByNumber(CheckCall, _pending_calls))


def _invoke_web_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """The Call on favor the bound ``invoke`` and ``line`` make, under the keys the checks read."""
    choice = invocation_choice(kwargs)
    if choice is None:
        return {}
    return {"invoke_being_id": choice.being_id, "invoke_line": choice.player_line}


def _band(kwargs: dict[str, Any]) -> str:
    """The band typed, or Normal when the line left it out."""
    band = kwargs.get("band")
    return DifficultyChoice.NORMAL.value if band is None else DifficultyChoice(band).value


@dataclass
class ListCatalogChecksAction(Action):
    """The catalog checks matching a word, or all of them. A listing."""

    key: str = "list_catalog_checks"
    name: str = "Find a Check"
    icon: str = "search"
    category: str = "checks"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"term": Text(optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.checks.catalog_invocation import (  # noqa: PLC0415
            render_catalog_listing,
            search_catalog,
        )

        query = str(kwargs.get("term") or "")
        matches = search_catalog(query, owner_sheet=actor.character_sheet)
        return ActionResult(success=True, message=render_catalog_listing(query, matches))


@dataclass
class RollCatalogCheckAction(SceneSelfCheckAction):
    """Roll a catalog check on yourself, at a band, with a Call on favor if you name a being."""

    key: str = "roll_catalog_check"

    inputs: ClassVar[dict[str, InputKind]] = {
        "check": Record(CatalogCheck(own=True)),
        "band": Choice(DifficultyChoice, optional=True),
        **invoke_inputs(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return SceneSelfCheckAction.execute(
            self,
            actor,
            context,
            check_type_ref=str(kwargs["check"].pk),
            difficulty=_band(kwargs),
            **_invoke_web_kwargs(kwargs),
        )


@dataclass
class ProposeCatalogCheckAction(ProposeCheckAction):
    """Propose a check the catalog lacks: its name and what it is for."""

    key: str = "propose_catalog_check"

    inputs: ClassVar[dict[str, InputKind]] = {"proposal": Text(), "intent": Text()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return ProposeCheckAction.execute(
            self,
            actor,
            context,
            proposed_name=kwargs["proposal"],
            intent=kwargs["intent"],
            situation_text=kwargs["intent"],
        )


@dataclass
class AnswerCallAction(AnswerCheckCallAction):
    """Answer a GM's call for a check, with a Call on favor if you name a being."""

    key: str = "answer_call"

    inputs: ClassVar[dict[str, InputKind]] = {"call": _PENDING_CALL, **invoke_inputs()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return AnswerCheckCallAction.execute(
            self, actor, context, call_id=kwargs["call"].pk, **_invoke_web_kwargs(kwargs)
        )


@dataclass
class DeclineCallAction(DeclineCheckCallAction):
    """Decline a GM's call for a check."""

    key: str = "decline_call"

    inputs: ClassVar[dict[str, InputKind]] = {"call": _PENDING_CALL}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return DeclineCheckCallAction.execute(self, actor, context, call_id=kwargs["call"].pk)


@dataclass
class CallCatalogCheckAction(CallForCheckAction):
    """Call for a catalog check from people who are here."""

    key: str = "call_catalog_check"

    inputs: ClassVar[dict[str, InputKind]] = {
        "check": Record(CatalogCheck(own=False)),
        "targets": Target(RealPerson(GMLevel.JUNIOR, anywhere=False), many=True),
        "band": Choice(DifficultyChoice, optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return CallForCheckAction.execute(
            self,
            actor,
            context,
            check_type_ref=str(kwargs["check"].pk),
            difficulty=_band(kwargs),
            targets=[character_of(each) for each in kwargs["targets"]],
        )
