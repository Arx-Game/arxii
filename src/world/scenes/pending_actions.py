"""What a pose shows of an action still waiting for its target's answer (#5381).

Owner ruling of 2026-12-05: when a player poses with a scene action on someone, the scene
sees only that the character is trying the action. The result exists once the target's
player has answered.

Nothing is stored for this. A request keeps no link to a pose, so the pose a request goes
with is worked out on read: the initiator persona's latest POSE row in the request's scene,
written at or before the request and no more than ``POSE_WINDOW`` before it. The web
composer posts the pose and then the request, so the two are a second or two apart.

Rules, each a leak the line must not open:

- The line carries the action's name and the target, and nothing else of the request: no
  difficulty, no effort, and nothing from the check context (goal, like, struggle, reverie).
- A request whose result is not posed to the room (a whisper, a mutter, table talk) never
  announces itself (``announces_to_room``).
- The line rides the pose row, so it reaches only the people the pose itself reaches.
- The target is named as the viewer knows them (``shown_names``, the naming an act mark's
  label uses), so a mask the viewer has not seen through stays a mask. The room-wide live
  frame has no viewer and carries no line; ``notify_request_pose_changed`` makes each page
  read the pose again.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta
from typing import TYPE_CHECKING

from django.db.models import OuterRef, Subquery

from world.scenes.action_constants import ActionDelivery, ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.constants import InteractionMode
from world.scenes.models import Interaction
from world.scenes.types import PendingActionPayload

if TYPE_CHECKING:
    from world.magic.services.pose_marks import PoseViewer

#: How long before a request its pose may have been written.
POSE_WINDOW = timedelta(seconds=60)

#: PLACEHOLDER wording, the owner's to replace: "<Actor> is trying <Action> on <target>."
PENDING_ACTION_LINE = "{actor} is trying {action} on {target}."


def announces_to_room(action_request: SceneActionRequest) -> bool:
    """Whether a pending ``action_request`` may be named on a pose the room reads.

    It must name an action (a template) and a target, and its result must be posed to
    the whole room. A whisper, a mutter and table talk stay with their own audience.
    """
    from world.scenes.action_services import resolve_delivery  # noqa: PLC0415

    template = action_request.action_template
    if template is None or action_request.target_persona_id is None:
        return False
    delivery = resolve_delivery(requested=action_request.delivery, template=template)
    return delivery == ActionDelivery.POSE


def _pose_of_request_subquery() -> Subquery:
    """The id of the pose a request goes with, as a subquery on ``SceneActionRequest``."""
    return Subquery(
        Interaction.objects.filter(
            scene_id=OuterRef("scene_id"),
            persona_id=OuterRef("initiator_persona_id"),
            mode=InteractionMode.POSE,
            timestamp__lte=OuterRef("created_at"),
            timestamp__gte=OuterRef("created_at") - POSE_WINDOW,
        )
        .order_by("-timestamp", "-id")
        .values("id")[:1]
    )


def pose_of_request(action_request: SceneActionRequest) -> Interaction | None:
    """The pose ``action_request`` goes with, or None when it was made with no pose."""
    return (
        Interaction.objects.filter(
            scene_id=action_request.scene_id,
            persona_id=action_request.initiator_persona_id,
            mode=InteractionMode.POSE,
            timestamp__lte=action_request.created_at,
            timestamp__gte=action_request.created_at - POSE_WINDOW,
        )
        .order_by("-timestamp", "-id")
        .first()
    )


def pending_requests_by_pose(
    interactions: Iterable[Interaction],
) -> dict[int, list[SceneActionRequest]]:
    """The pending requests each of ``interactions`` shows, keyed by the pose's id.

    One query finds the pending requests of the rows' scenes and writers with the pose
    each goes with; a second reads those requests only when some were found. Only a
    stored POSE row in a scene can carry one.
    """
    poses = [
        row
        for row in interactions
        if row.mode == InteractionMode.POSE and row.scene_id is not None and not row.is_unstored
    ]
    if not poses:
        return {}
    pose_ids = {row.pk for row in poses}
    pairs = (
        SceneActionRequest.objects.filter(
            status=ActionRequestStatus.PENDING,
            scene_id__in={row.scene_id for row in poses},
            initiator_persona_id__in={row.persona_id for row in poses},
            target_persona__isnull=False,
            action_template__isnull=False,
        )
        .annotate(pose_id=_pose_of_request_subquery())
        .values_list("pk", "pose_id")
    )
    pose_by_request = {pk: pose_id for pk, pose_id in pairs if pose_id in pose_ids}
    if not pose_by_request:
        return {}
    by_pose: dict[int, list[SceneActionRequest]] = {}
    requests = (
        SceneActionRequest.objects.filter(pk__in=pose_by_request)
        .select_related("action_template", "target_persona")
        .order_by("created_at", "pk")
    )
    for action_request in requests:
        if announces_to_room(action_request):
            by_pose.setdefault(pose_by_request[action_request.pk], []).append(action_request)
    return by_pose


def pending_actions_payload(
    requests: Iterable[SceneActionRequest],
    viewer: PoseViewer | None,
    *,
    actor_name: str,
) -> list[PendingActionPayload]:
    """What ``viewer`` reads of the pending ``requests`` on one pose.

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
        action_name = row.action_template.name
        payload.append(
            PendingActionPayload(
                action_name=action_name,
                target_name=target_name,
                line=PENDING_ACTION_LINE.format(
                    actor=actor_name, action=action_name, target=target_name
                ),
            )
        )
    return payload


def notify_request_pose_changed(action_request: SceneActionRequest) -> None:
    """Tell the readers of the request's pose to read it again.

    Called when a request that announces itself is made, and when it is answered, so the
    line appears and goes without a reload. A request that does not announce itself tells
    nobody: a frame about its pose would say that something happened.
    """
    if not announces_to_room(action_request):
        return
    from world.scenes.interaction_services import notify_interaction_changed  # noqa: PLC0415

    pose = pose_of_request(action_request)
    if pose is not None:
        notify_interaction_changed(pose)


__all__ = [
    "PENDING_ACTION_LINE",
    "POSE_WINDOW",
    "announces_to_room",
    "notify_request_pose_changed",
    "pending_actions_payload",
    "pending_requests_by_pose",
    "pose_of_request",
]
