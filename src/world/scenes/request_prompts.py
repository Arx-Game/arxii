"""What telnet reads of an action that waits for its target's answer (#5777).

The web shows a waiting ``SceneActionRequest`` as a prompt with buttons
(``ConsentPrompt.tsx``). A player on telnet has no such prompt, so the game sends the target
one line: what is being tried, by the face they see, and the two replies to type. The line
goes to sessions with no web page open, as ``_tell_check_targets`` sends a check call, so
nobody is asked twice.

``awaiting_note`` is the other half, for the person who acted: an unplayed NPC has answered by
the time the request returns, so only a request that waits says that it waits.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.scenes.action_constants import ActionRequestStatus

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.scenes.action_models import SceneActionRequest

_REPLIES = "Type |waccept {pk}|n to agree or |wdeny {pk}|n to refuse."
_RESIST_REPLY = "You can resist this but not refuse it. Type |waccept {pk}|n to roll."


def awaiting_note(request: SceneActionRequest) -> str:
    """The sentence saying a request waits for its answer, blank for one that does not."""
    if request.status != ActionRequestStatus.PENDING:
        return ""
    return f"Awaiting their response (request #{request.pk})."


def tell_waiting_target(request: SceneActionRequest) -> None:
    """Tell the target of a waiting request, on telnet, what is asked and what to type.

    A request that has been answered, or that names nobody, tells nobody. A Boon is left out:
    the line cannot yet say what is being asked for (#5430). So is a target who has blocked or
    muted the one who asks.
    """
    from world.scenes.block_services import social_control_excluded_target_ids  # noqa: PLC0415
    from world.scenes.boon_services import BOON_ACTION_KEYS  # noqa: PLC0415
    from world.scenes.interaction_services import send_text_to_non_web  # noqa: PLC0415

    target = request.target_persona
    if (
        target is None
        or request.status != ActionRequestStatus.PENDING
        or request.action_key in BOON_ACTION_KEYS
        or social_control_excluded_target_ids(
            initiator_persona=request.initiator_persona, target_personas=[target]
        )
    ):
        return
    send_text_to_non_web(target.character_sheet.character, waiting_line(request))


def waiting_line(request: SceneActionRequest) -> str:
    """What the target of a waiting request reads: what is asked, and the replies to type."""
    asked = _what_is_asked(request, request.target_persona.character_sheet)
    # A masked actor's description opens in lower case ("a person wearing ...").
    return f"{asked[:1].upper()}{asked[1:]} {_reply_words(request)}"


def _what_is_asked(request: SceneActionRequest, reader: CharacterSheet) -> str:
    """The sentence for ``reader``, the one the web's prompt shows for the same request.

    The actor is named as ``reader`` knows the face they wear, never by who is under it.
    """
    from actions.definitions.conditions import TreatConditionAction  # noqa: PLC0415
    from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
        ANIMA_RITUAL_ACTION_KEY,
        ritual_request_sentence,
    )
    from world.scenes.pending_actions import attempt_line  # noqa: PLC0415
    from world.scenes.persona_display import resolve_display_for_viewer  # noqa: PLC0415

    actor, _seen_through = resolve_display_for_viewer(
        request.initiator_persona, viewer_sheet=reader
    )
    if request.action_key == ANIMA_RITUAL_ACTION_KEY:
        return ritual_request_sentence(request, actor)
    if request.action_key == TreatConditionAction.key:
        return f"{actor} wants to use {request.treatment.name} on you."
    if request.is_standalone_cast:
        return _cast_sentence(request, actor, reader)
    if request.action_template_id is not None:
        line = attempt_line(
            request,
            actor_name=actor,
            target_name=request.target_persona.name,
            viewer_sheet=reader,
        )
        return f"{line} The technique is {request.technique.name}." if request.technique else line
    from world.scenes.action_serializers import action_display_name  # noqa: PLC0415

    return f"{actor} wants to use {action_display_name(request.action_key)} on you."


def _cast_sentence(request: SceneActionRequest, actor: str, reader: CharacterSheet) -> str:
    """A cast waits only because it would pull its target into a dangerous fight (#777)."""
    from world.combat.cast_seed import encounter_requiring_risk_acknowledgement  # noqa: PLC0415

    sentence = f"{actor} wants to cast {request.technique.name} on you."
    encounter = encounter_requiring_risk_acknowledgement(request.scene, reader)
    if encounter is None:
        return sentence
    risk = encounter.get_risk_level_display().lower()
    return f"{sentence} If you agree, you join a fight whose risk is {risk}."


def _reply_words(request: SceneActionRequest) -> str:
    """What to type to answer, for a target who may refuse or only resist (#4418)."""
    from world.scenes.action_services import request_is_resist_only  # noqa: PLC0415

    words = _RESIST_REPLY if request_is_resist_only(request) else _REPLIES
    return words.format(pk=request.pk)
