"""What an interaction shows of an action still waiting for its target's answer (#5381).

Owner rulings of 2026-12-05 and 2026-12-06: when a player sends a pose, a say, a whisper
or table talk with a scene action on someone, the people who can see that interaction
read that the character is trying the action: "Tehom is trying to intimidate Ser Aldric."
The player may say what it is for: "Sharlotte is trying to seduce Ser Aldric into leaving
with her." The result exists once the target's player has answered.

The request stores the interaction it came with (``SceneActionRequest.source_interaction``),
set when the request is made and never guessed afterwards. The sentence is composed here,
on read, for each viewer:

    "<Actor> is trying to <attempt phrase>[ <aim>]."

- The attempt phrase is the action template's staff-written ``attempt_phrase`` with the
  target placed in it (``actions.attempt_phrases``), or the action's name followed by the
  target when staff have written none.
- The aim is the optional tail the initiator wrote (``SceneActionRequest.aim``).

Rules, each a leak the line must not open:

- The line carries the act, the target and the aim, and nothing else of the request: no
  difficulty, no effort, and nothing from the check context (goal, like, struggle,
  reverie).
- The line rides the row of the interaction the request came with, so it reaches exactly
  the people that interaction reaches and no second visibility rule exists: the room for
  a pose or a say, the target and the writer for a whisper, the table for table talk.
  How the action's RESULT will be delivered does not decide it.
- A request made with no interaction (the action panel, a telnet verb) shows the room
  nothing until its result. So does a request in an ephemeral scene, which stores no
  interaction for the line to ride.
- The target is named as the viewer knows them (``shown_names``, the naming an act mark's
  label uses), so a mask the viewer has not seen through stays a mask, and the target's
  pronouns are the neutral ones unless the viewer may see who is behind the face the target
  presents (``identity_revealed_to_viewer``, the rule for every identity-linked word), so a
  named alternate identity whose link stays hidden is neutral too. The actor is named as
  the row names its writer for this viewer. The room-wide live frame has no viewer and
  carries no line; ``notify_request_interaction_changed`` makes each page read the row
  again.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError

from actions.attempt_phrases import (
    NEUTRAL_PRONOUNS,
    TargetPronouns,
    pronouns_from,
    render_attempt_phrase,
)
from world.scenes.action_constants import ACTION_AIM_MAX_LENGTH, ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.models import Interaction
from world.scenes.persona_display import identity_revealed_to_viewer
from world.scenes.types import PendingActionPayload

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.services.pose_marks import PoseViewer
    from world.scenes.models import Persona, Scene

#: PLACEHOLDER wording, the owner's to replace: what a reader of the interaction is shown.
ATTEMPT_LINE = "{actor} is trying to {attempt}."

#: PLACEHOLDER wording: what the initiator is told on telnet when the request opens.
OWN_ATTEMPT_LINE = "You try to {attempt}."

#: Marks that already end a sentence, so an aim that ends in one gets no second full stop.
_SENTENCE_ENDINGS = (".", "!", "?", "…")

MSG_AIM_TOO_LONG = f"Keep it to {ACTION_AIM_MAX_LENGTH} characters."
MSG_AIM_ONE_LINE = "Write it on one line."
MSG_AIM_NEEDS_TARGET = "Only an action on someone can say what it is for."
MSG_INTERACTION_NOT_YOURS = "That action can only go with something you wrote in this scene."


def clean_aim(text: str) -> str:
    """The aim a player wrote, stripped, or ``ValidationError`` when it cannot be kept.

    One line of at most ``ACTION_AIM_MAX_LENGTH`` characters. Blank is allowed: the aim
    is optional. Every path that takes an aim (the REST serializer, telnet, a direct
    service call) checks it here.
    """
    aim = text.strip()
    if "\n" in aim or "\r" in aim:
        raise ValidationError(MSG_AIM_ONE_LINE)
    if len(aim) > ACTION_AIM_MAX_LENGTH:
        raise ValidationError(MSG_AIM_TOO_LONG)
    return aim


def source_interaction_for(
    *, scene: Scene, initiator_persona: Persona, interaction: Interaction | None
) -> Interaction | None:
    """The interaction a new request is stored with, or ``ValidationError``.

    ``interaction`` is the one the caller says the action was sent with. It must be the
    initiator's own writing (any face of the same character) in the request's scene. An
    unstored row (an ephemeral scene writes none) gives None: there is nothing to link.
    """
    if interaction is None or interaction.is_unstored:
        return None
    if (
        interaction.scene_id != scene.pk
        or interaction.persona.character_sheet_id != initiator_persona.character_sheet_id
    ):
        raise ValidationError(MSG_INTERACTION_NOT_YOURS)
    return interaction


def target_pronouns(
    action_request: SceneActionRequest,
    *,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> TargetPronouns:
    """The target's pronouns as ``viewer_sheet`` may read them.

    The true character's pronouns only when the viewer may see who is behind the face the
    target presents now (``identity_revealed_to_viewer``: their own face, staff, the primary
    public face, a mask they have seen through). Behind a mask, and behind a named alternate
    identity whose link to the primary stays hidden, they are the neutral set: the true
    character's pronouns would say something that face does not.
    """
    persona = action_request.target_persona
    if persona is None:
        return NEUTRAL_PRONOUNS
    sheet = persona.character_sheet
    face = sheet.active_persona if sheet.active_persona_id else persona
    if not identity_revealed_to_viewer(face, viewer_sheet=viewer_sheet, is_staff=is_staff):
        return NEUTRAL_PRONOUNS
    return pronouns_from(sheet.pronoun_subject, sheet.pronoun_object, sheet.pronoun_possessive)


def attempt_text(
    action_request: SceneActionRequest,
    *,
    target_name: str,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> str:
    """The act, the target and the aim: "seduce Ser Aldric into leaving with her".

    Nothing else of the request is read here, and nothing else may be added.
    """
    template = action_request.action_template
    attempt = render_attempt_phrase(
        template.attempt_phrase,
        action_name=template.name,
        target_name=target_name,
        pronouns=target_pronouns(action_request, viewer_sheet=viewer_sheet, is_staff=is_staff),
    )
    aim = action_request.aim.strip()
    return f"{attempt} {aim}" if aim else attempt


def _sentence(pattern: str, **parts: str) -> str:
    """``pattern`` filled in, without a second full stop after an aim that ends a sentence."""
    line = pattern.format(**parts)
    body = line[:-1]
    return body if body.endswith(_SENTENCE_ENDINGS) else line


def attempt_line(
    action_request: SceneActionRequest,
    *,
    actor_name: str,
    target_name: str,
    viewer_sheet: CharacterSheet | None,
    is_staff: bool = False,
) -> str:
    """The sentence a reader of the interaction is shown."""
    return _sentence(
        ATTEMPT_LINE,
        actor=actor_name,
        attempt=attempt_text(
            action_request,
            target_name=target_name,
            viewer_sheet=viewer_sheet,
            is_staff=is_staff,
        ),
    )


def own_attempt_line(action_request: SceneActionRequest) -> str:
    """What the initiator is told when the request opens: "You try to calm Hobb down."

    The initiator named the target themselves, so it reads by the target persona's name
    and the pronouns are the ones the initiator may read (``target_pronouns``).
    """
    target = action_request.target_persona
    return _sentence(
        OWN_ATTEMPT_LINE,
        attempt=attempt_text(
            action_request,
            target_name=target.name,
            viewer_sheet=action_request.initiator_persona.character_sheet,
        ),
    )


def pending_requests_by_interaction(
    interactions: Iterable[Interaction],
) -> dict[int, list[SceneActionRequest]]:
    """The pending requests each of ``interactions`` shows, keyed by the interaction's id.

    One query for a feed page, through the stored link. A row of any mode can carry one;
    an unstored row cannot.
    """
    ids = {row.pk for row in interactions if not row.is_unstored}
    if not ids:
        return {}
    requests = (
        SceneActionRequest.objects.filter(
            status=ActionRequestStatus.PENDING,
            source_interaction_id__in=ids,
            target_persona__isnull=False,
            action_template__isnull=False,
        )
        .select_related("action_template", "target_persona__character_sheet")
        .order_by("created_at", "pk")
    )
    by_interaction: dict[int, list[SceneActionRequest]] = {}
    for action_request in requests:
        by_interaction.setdefault(action_request.source_interaction_id, []).append(action_request)
    return by_interaction


def pending_actions_payload(
    requests: Iterable[SceneActionRequest],
    viewer: PoseViewer | None,
    *,
    actor_name: str,
) -> list[PendingActionPayload]:
    """What ``viewer`` reads of the pending ``requests`` on one interaction.

    ``actor_name`` is the name the row already gives its writer for this viewer. A viewer
    of None is the room-wide live frame or a reader who is not signed in: no line. A
    target with no face to show is left out rather than named another way.
    """
    rows = list(requests)
    if viewer is None or not rows:
        return []
    from world.magic.services.kindling import shown_names  # noqa: PLC0415

    target_sheet_ids = {row.target_persona.character_sheet_id for row in rows}
    names = shown_names(viewer.sheet, target_sheet_ids, is_staff=viewer.is_staff)
    payload: list[PendingActionPayload] = []
    for row in rows:
        target_name = names.get(row.target_persona.character_sheet_id)
        if not target_name:
            continue
        payload.append(
            PendingActionPayload(
                action_name=row.action_template.name,
                target_name=target_name,
                line=attempt_line(
                    row,
                    actor_name=actor_name,
                    target_name=target_name,
                    viewer_sheet=viewer.sheet,
                    is_staff=viewer.is_staff,
                ),
            )
        )
    return payload


def notify_request_interaction_changed(action_request: SceneActionRequest) -> None:
    """Tell the readers of the request's interaction to read it again.

    Called when a request is made, and when it is answered, so the line appears and goes
    without a reload. The frame goes to that interaction's own audience and carries ids
    only. A request with no interaction tells nobody.
    """
    if action_request.source_interaction_id is None:
        return
    interaction = action_request.source_interaction
    if interaction is None:
        return
    from world.scenes.interaction_services import notify_interaction_changed  # noqa: PLC0415

    notify_interaction_changed(interaction)


__all__ = [
    "ATTEMPT_LINE",
    "MSG_AIM_NEEDS_TARGET",
    "MSG_AIM_ONE_LINE",
    "MSG_AIM_TOO_LONG",
    "MSG_INTERACTION_NOT_YOURS",
    "OWN_ATTEMPT_LINE",
    "attempt_line",
    "attempt_text",
    "clean_aim",
    "notify_request_interaction_changed",
    "own_attempt_line",
    "pending_actions_payload",
    "pending_requests_by_interaction",
    "source_interaction_for",
    "target_pronouns",
]
