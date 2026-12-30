"""Scene lifecycle actions: start/finish a scene."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.contrib.auth.models import AnonymousUser
from django.db import models, transaction
from django.db.models import Q, QuerySet

from actions.base import Action
from actions.definitions.beat_routing import NO_SUCH_BEAT
from actions.definitions.row_inputs import RowByNumber
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.inputs.kinds import Choice, InputKind, Number, Record, Text
from actions.types import ActionContext, ActionResult, TargetType
from commands.exceptions import CommandError
from world.stories.models import Beat

# Repeated failure messages, extracted to satisfy S1192 (duplicate string literals).
_NO_ACTIVE_SCENE_MSG = "There is no active scene here."

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Scene


def _active_scene_for_room(room: ObjectDB) -> Scene | None:
    """Return the active RP Scene for a room, or None (excludes battle-backed scenes, #2010)."""
    from world.scenes.models import Scene as SceneModel  # noqa: PLC0415

    return SceneModel.objects.active_for_room(room).first()


@dataclass
class StartSceneAction(Action):
    """Start a scene in the actor's current room.

    If no active scene exists, creates one and grants co-ownership to every
    present PC with a controlling account.  If a scene is already active, the
    actor is recorded as a (non-owner) participant and informed.  Ungated.
    """

    key: str = "start_scene"
    name: str = "Start Scene"
    icon: str = "play"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    inputs: ClassVar[dict[str, InputKind]] = {"name": Text(optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.place_services import (  # noqa: PLC0415
            ensure_scene_for_location,
            lock_room_for_scene,
        )
        from world.scenes.precapture_services import (  # noqa: PLC0415
            capture_prescene_interactions,
        )
        from world.scenes.scene_admin_services import (  # noqa: PLC0415
            add_present_as_co_owners,
            enroll_present_table_gms,
            resolve_actor_account,
        )

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        # One transaction: ``create_scene_in_room`` announces the scene when it commits,
        # and the announcement tells each page whether its player owns the scene.
        with transaction.atomic():
            lock_room_for_scene(room)
            scene = _active_scene_for_room(room)
            if scene is None:
                # The name the starter typed (``scene start <name>``) or sent; until
                # #3657's journey asked, it was parsed and then dropped here.
                scene = ensure_scene_for_location(
                    room,
                    name=kwargs.get("name") or None,
                    by_account=resolve_actor_account(actor),
                )
                add_present_as_co_owners(scene, room)
                enroll_present_table_gms(scene, room)
                # #3069 sub-item 4: fold prior unattached RP into the scene right as it
                # starts — the single seam both telnet and web reach for scene creation.
                capture = capture_prescene_interactions(scene, room, actor)
                message = "A scene begins."
                if capture.pending_consent_count:
                    plural = "s" if capture.pending_consent_count != 1 else ""
                    message += (
                        f" ({capture.pending_consent_count} other player{plural} must agree "
                        "before their earlier poses join the scene.)"
                    )
                return ActionResult(success=True, message=message)

        # Scene already exists — join the actor as a non-owner participant.
        account = resolve_actor_account(actor)
        if account is not None:
            from world.scenes.models import SceneParticipation  # noqa: PLC0415

            SceneParticipation.objects.get_or_create(
                scene=scene,
                account=account,
                defaults={"is_owner": False},
            )
        # A table-owning GM arriving after scene start still gets flagged (#2113).
        enroll_present_table_gms(scene, room)
        # Whoever that made a GM sees in the room panel that they may end the scene (#5778).
        room._broadcast_room_state()  # noqa: SLF001
        return ActionResult(success=True, message="A scene is already active here.")


@dataclass
class FinishSceneAction(Action):
    """Finish the active scene in the actor's current room.

    Gated: only the scene's GM, a co-owner, or a staff account may finish the
    scene.  Delegates to ``finish_scene_full`` for the full orchestration.
    """

    key: str = "finish_scene"
    name: str = "Finish Scene"
    icon: str = "stop-circle"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.scene_admin_services import (  # noqa: PLC0415
            actor_can_administer_scene,
            finish_scene_full,
            resolve_actor_account,
        )

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        scene = _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=False, message=_NO_ACTIVE_SCENE_MSG)

        if not actor_can_administer_scene(actor, scene):
            return ActionResult(
                success=False,
                message="Only the scene's GM or an owner can finish the scene.",
            )

        finish_scene_full(scene, by_account=resolve_actor_account(actor))
        return ActionResult(success=True, message="The scene comes to a close.")


class ScenePrivacyWord(models.TextChoices):
    """Who reads a scene, as the people who run it may set it while it runs."""

    PUBLIC = "public", "public"
    PRIVATE = "private", "private"


@dataclass
class SetScenePrivacyAction(Action):
    """Make the running scene here public or private, for its earlier poses as well.

    For this scene's own GM, its owners and staff; a GM with no part in it is refused, because
    earlier poses are opened too. The room is told, and the line stays in the scene's log. A room
    on the public list holds only public scenes (#1287), and a scene that keeps no record
    never starts keeping one.
    """

    key: str = "set_scene_privacy"
    name: str = "Set Scene Privacy"
    icon: str = "eye"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    inputs: ClassVar[dict[str, InputKind]] = {"privacy": Choice(ScenePrivacyWord)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415
        from world.gm.prompt_services import account_can_gm_scene  # noqa: PLC0415
        from world.scenes.constants import SceneAction  # noqa: PLC0415
        from world.scenes.narrator import narrate_room_outcome  # noqa: PLC0415
        from world.scenes.services import broadcast_scene_message  # noqa: PLC0415

        privacy = ScenePrivacyWord(kwargs["privacy"])
        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        scene = _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=False, message=_NO_ACTIVE_SCENE_MSG)

        refusal = None
        account = actor.account or actor.active_account
        if account is None or not account_can_gm_scene(account, scene):
            refusal = "Only the scene's GM or an owner can make it public or private."
        elif scene.is_ephemeral:
            refusal = "This scene keeps no record."
        elif privacy == ScenePrivacyWord.PRIVATE and room_is_publicly_listed(room):
            refusal = "Scenes in a public room are always public."
        if refusal is not None:
            return ActionResult(success=False, message=refusal)
        if scene.privacy_mode == privacy.value:
            return ActionResult(success=True, message=f"The scene is already {privacy.value}.")

        scene.privacy_mode = privacy.value
        scene.save(update_fields=["privacy_mode"])
        narrate_room_outcome(room, f"The scene is now {privacy.value}.")
        # A GM who follows from elsewhere gets only the first; the second carries the whole room.
        broadcast_scene_message(scene, SceneAction.UPDATE)
        room._broadcast_room_state()  # noqa: SLF001
        return ActionResult(success=True)


def _resolve_gm_grant_target(
    actor: ObjectDB,
    room: ObjectDB,
    target_name: str,
    *,
    scene: Scene,
) -> tuple[CharacterSheet, AccountDB] | ActionResult:
    """Resolve + validate a ``scene gm <name>`` target.

    Returns ``(target_sheet, target_account)`` on success, or the failure
    ``ActionResult`` to return immediately. Extracted from ``execute()`` to keep
    its own return-statement count low (PLR0911), mirroring
    ``gm_combat.py``'s ``_validate_add_opponent_kwargs`` pattern.
    """
    from core_management.permissions import is_staff_observer  # noqa: PLC0415
    from world.gm.models import GMProfile  # noqa: PLC0415
    from world.scenes.real_person import sheet_in_room_for_gm_tool  # noqa: PLC0415
    from world.scenes.scene_admin_services import resolve_actor_account  # noqa: PLC0415

    target_name = target_name.strip()
    if not target_name:
        return ActionResult(success=False, message="Name a present character.")

    account = resolve_actor_account(actor)
    gm_standing = is_staff_observer(actor) or (account is not None and scene.is_gm(account))
    try:
        # A co-owner may grant too, but only GM standing finds a masked character by real
        # name (#5403).
        target_sheet = sheet_in_room_for_gm_tool(
            actor, target_name, room=room, gate_passed=gm_standing
        )
    except CommandError as err:
        return ActionResult(success=False, message=str(err))

    target_account = resolve_actor_account(target_sheet.character)
    if target_account is None:
        return ActionResult(
            success=False,
            message="No player is playing that character.",
        )

    try:
        target_account.gm_profile  # noqa: B018 - side effect: triggers reverse lookup
    except GMProfile.DoesNotExist:
        return ActionResult(success=False, message="That account is not an approved GM.")

    return target_sheet, target_account


@dataclass
class GrantSceneGMAction(Action):
    """Explicitly grant ``is_gm`` to a present, approved GM account (#2113).

    The fallback for cases ``enroll_present_table_gms`` auto-detection can't reach
    (pickup games, guest players, an Assistant GM the scene owner wants to
    co-adjudicate). Gated: the actor must already administer the scene
    (``actor_can_administer_scene`` — is_gm / co-owner / staff / is_story_runner) and
    the target account must hold a ``GMProfile`` (any level — approval is itself the
    trust gate; no ``GMLevel`` tier check here).
    """

    key: str = "grant_scene_gm"
    name: str = "Grant Scene GM"
    icon: str = "shield"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.models import SceneParticipation  # noqa: PLC0415
        from world.scenes.scene_admin_services import actor_can_administer_scene  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        scene = _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=False, message=_NO_ACTIVE_SCENE_MSG)

        if not actor_can_administer_scene(actor, scene):
            return ActionResult(
                success=False,
                message="Only the scene's GM or an owner can grant GM status.",
            )

        resolved = _resolve_gm_grant_target(
            actor, room, kwargs.get("target_name") or "", scene=scene
        )
        if isinstance(resolved, ActionResult):
            return resolved
        target_sheet, target_account = resolved

        SceneParticipation.objects.update_or_create(
            scene=scene,
            account=target_account,
            defaults={"is_gm": True},
        )
        # The new GM's room panel shows what a GM may do as soon as they are one (#5778).
        room._broadcast_room_state()  # noqa: SLF001
        return ActionResult(
            success=True,
            message=f"{target_sheet.character.get_display_name(actor)} is now a GM of this scene.",
        )


@dataclass
class MarkDecisiveCheckAction(Action):
    """Mark the next graded check in this scene as decisive for a beat (#1748).

    Creates a DecisiveCheckMarker (PENDING) and activates stakes contracts.
    When the next social check resolves, its CheckOutcome propagates to
    record_outcome_tier_completion — the same seam combat and missions use.

    Gated: the actor must administer the scene (actor_can_administer_scene).
    """

    key: str = "mark_decisive_check"
    name: str = "Mark Decisive Check"
    icon: str = "gavel"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.scene_admin_services import (  # noqa: PLC0415
            actor_can_administer_scene,
            resolve_actor_account,
        )

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        scene = _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=False, message=_NO_ACTIVE_SCENE_MSG)

        if not actor_can_administer_scene(actor, scene):
            return ActionResult(
                success=False,
                message="Only the scene's GM or an owner can mark a decisive check.",
            )

        if kwargs.get("cancel", False):
            return self._cancel_marker(scene)
        return self._create_marker(scene, actor, kwargs.get("beat_id"), resolve_actor_account)

    @staticmethod
    def _cancel_marker(scene: Scene) -> ActionResult:
        from world.scenes.decisive_check_services import (  # noqa: PLC0415
            DecisiveCheckError,
            cancel_decisive_check_marker,
            get_pending_marker,
        )

        marker = get_pending_marker(scene)
        if marker is None:
            return ActionResult(
                success=False,
                message="There is no pending decisive-check marker to cancel.",
            )
        try:
            cancel_decisive_check_marker(marker=marker)
        except DecisiveCheckError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Decisive-check marker cancelled.")

    @staticmethod
    def _create_marker(
        scene: Scene,
        actor: ObjectDB,
        beat_id: Any,
        resolve_account: Any,
    ) -> ActionResult:
        from world.scenes.decisive_check_services import (  # noqa: PLC0415
            DecisiveCheckError,
            create_decisive_check_marker,
        )
        from world.stories.models import Beat  # noqa: PLC0415

        if not beat_id:
            return ActionResult(success=False, message="Usage: scene decisive <beat-id>")

        no_such_beat = ActionResult(success=False, message=NO_SUCH_BEAT)
        try:
            beat = Beat.objects.get(pk=int(beat_id))
        except (Beat.DoesNotExist, ValueError, TypeError):
            return no_such_beat

        account = resolve_account(actor)
        if not _beats_known_in(scene, account).filter(pk=beat.pk).exists():
            return no_such_beat
        try:
            create_decisive_check_marker(scene=scene, beat=beat, created_by=account)
        except DecisiveCheckError as exc:
            return ActionResult(success=False, message=exc.user_message)

        risk_label = beat.get_risk_display() if hasattr(beat, "get_risk_display") else beat.risk
        return ActionResult(
            success=True,
            message=(
                f"Decisive check marked for beat #{beat.pk} "
                f"(risk: {risk_label}). The next graded check in this scene "
                f"will resolve it."
            ),
        )


@dataclass
class TruncatePrecaptureAction(Action):
    """List or drop leading pre-scene-captured poses (#3069 sub-item 4).

    Gated by ``actor_owns_scene`` — owner, staff, or story-runner, and not a GM who does
    not own the scene; matches the ruling's "starter/owner (or staff)".
    Called with no cutoff kwarg, lists the captured poses (oldest first, 1-indexed) so
    the caller can pick a cutoff; called with ``interaction_id`` or ``position``, drops
    everything captured before that pose. Shared by telnet ``scene capture [<n>]`` and
    the web ``SceneViewSet.truncate_precapture`` endpoint.

    Scene resolution mirrors ``locations.py``'s ``_resolve_room`` convention: an
    explicit ``scene_id`` kwarg (the web path — the starter may be truncating from the
    scene detail page well after having walked away, which is the whole premise of
    late-capture RP) resolves that scene directly; otherwise falls back to the actor's
    current room's active scene (the telnet path, where the actor is presumed to still
    be standing there).
    """

    key: str = "truncate_precapture"
    name: str = "Truncate Pre-Scene Capture"
    icon: str = "scissors"
    category: str = "scenes"
    target_type: TargetType = TargetType.AREA

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.precapture_services import (  # noqa: PLC0415
            list_precaptured,
            truncate_precaptured,
        )
        from world.scenes.scene_admin_services import actor_owns_scene  # noqa: PLC0415

        resolved = self._resolve_scene(actor, kwargs)
        if isinstance(resolved, ActionResult):
            return resolved
        scene = resolved

        if not actor_owns_scene(actor, scene):
            return ActionResult(
                success=False,
                message=(
                    "Only the scene's owner or staff can remove poses captured before it started."
                ),
            )

        interaction_id = kwargs.get("interaction_id")
        position = kwargs.get("position")
        if interaction_id is None and position is None:
            captured = list_precaptured(scene)
            # A page can ask for a character nobody is logged in as.
            viewer = actor.account or actor.active_account
            readable = set(captured.readable_by(viewer).values_list("pk", flat=True))
            # Numbered before a block hides any, since `position` counts them all.
            lines = [
                f"{i}. {ia.persona.name}: {ia.content[:60]}"
                for i, ia in enumerate(captured, start=1)
                if ia.pk in readable
            ]
            if not lines:
                return ActionResult(success=True, message="No pre-scene poses were captured.")
            return ActionResult(
                success=True,
                message="\n".join(["Pre-scene captured poses:", *lines]),
            )

        try:
            count = truncate_precaptured(
                scene,
                interaction_id=interaction_id,
                position=position,
            )
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        return ActionResult(
            success=True,
            message=(
                f"You dropped {count} pose(s) from before the scene. The scene now starts later."
            ),
        )

    @staticmethod
    def _resolve_scene(actor: ObjectDB, kwargs: dict[str, Any]) -> Scene | ActionResult:
        """Explicit ``scene_id`` kwarg first (web), else the actor's room (telnet)."""
        from world.scenes.models import Scene as SceneModel  # noqa: PLC0415

        scene_id = kwargs.get("scene_id")
        if scene_id is not None:
            scene = SceneModel.objects.filter(pk=scene_id).first()
            if scene is None:
                return ActionResult(success=False, message="No such scene.")
            return scene

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        scene = _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=False, message=_NO_ACTIVE_SCENE_MSG)
        return scene


# -- the telnet verbs of ``scene`` (#5350) ------------------------------------------------------


def _beats_known_in(scene: Scene | None, account: AccountDB | None) -> QuerySet[Beat]:
    """The beats ``account`` may name in ``scene``: those they see (``beats_seen_by``), and for
    a GM of the scene those of the episodes the scene is linked to."""
    from world.stories.permissions import beats_seen_by  # noqa: PLC0415

    seen = beats_seen_by(account or AnonymousUser(), Beat.objects.all())
    if scene is None or not scene.is_gm(account):
        return seen
    linked = Beat.objects.filter(episode__episode_scenes__scene=scene)
    return Beat.objects.filter(Q(pk__in=seen.values("pk")) | Q(pk__in=linked.values("pk")))


def _known_beats(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - a scope takes the actor
) -> Any:
    room = actor.location
    scene = None if room is None else _active_scene_for_room(room)
    return _beats_known_in(scene, actor.active_account)


@dataclass
class GrantSceneGMByNameAction(GrantSceneGMAction):
    """Grant GM status to a present, approved GM named on the line: the telnet verb, over
    ``grant_scene_gm``."""

    key: str = "grant_scene_gm_named"

    inputs: ClassVar[dict[str, InputKind]] = {"person": Text()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return GrantSceneGMAction.execute(self, actor, context, target_name=kwargs["person"])


@dataclass
class ListPrecapturedAction(TruncatePrecaptureAction):
    """List the poses captured before the scene began, oldest first. A listing."""

    key: str = "list_precaptured"

    inputs: ClassVar[dict[str, InputKind]] = {}


@dataclass
class DropPrecapturedAction(TruncatePrecaptureAction):
    """Drop every captured pose before the one numbered in the listing."""

    key: str = "drop_precaptured"

    inputs: ClassVar[dict[str, InputKind]] = {"position": Number(minimum=1)}


@dataclass
class MarkDecisiveBeatAction(MarkDecisiveCheckAction):
    """Mark the next graded check as decisive for the beat numbered."""

    key: str = "mark_decisive_beat"

    inputs: ClassVar[dict[str, InputKind]] = {"beat": Record(RowByNumber(Beat, _known_beats))}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return MarkDecisiveCheckAction.execute(self, actor, context, beat_id=kwargs["beat"].pk)


@dataclass
class CancelDecisiveAction(MarkDecisiveCheckAction):
    """Cancel the decisive marker waiting on the scene."""

    key: str = "cancel_decisive"

    inputs: ClassVar[dict[str, InputKind]] = {}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return MarkDecisiveCheckAction.execute(self, actor, context, cancel=True)


@dataclass
class DecisiveStatusAction(Action):
    """What decisive marker waits on the scene. A listing."""

    key: str = "decisive_status"
    name: str = "Decisive Marker"
    icon: str = "gavel"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.decisive_check_services import get_pending_marker  # noqa: PLC0415

        room = actor.location
        scene = None if room is None else _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=False, message=_NO_ACTIVE_SCENE_MSG)
        none_pending = ActionResult(
            success=True, message="No decisive check is pending in this scene."
        )
        marker = get_pending_marker(scene)
        if marker is None:
            return none_pending
        beat = marker.beat
        if not _beats_known_in(scene, actor.active_account).filter(pk=beat.pk).exists():
            return none_pending
        return ActionResult(
            success=True,
            message=(
                f"Pending decisive marker: beat #{beat.pk} (risk: {beat.get_risk_display()}). "
                "The next graded check will resolve it."
            ),
        )


@dataclass
class SceneStatusAction(Action):
    """The scene here and its round, in one line. A listing."""

    key: str = "scene_status"
    name: str = "Scene Status"
    icon: str = "info"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.constants import ACTIVE_SCENE_ROUND_STATUSES  # noqa: PLC0415
        from world.scenes.models import SceneRound  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        scene = _active_scene_for_room(room)
        if scene is None:
            return ActionResult(success=True, message="No active scene here.")
        rnd = SceneRound.objects.filter(
            room_id=room.pk, status__in=ACTIVE_SCENE_ROUND_STATUSES
        ).first()
        label = f"{scene.name or '(unnamed)'} ({scene.get_privacy_mode_display().lower()})"
        if rnd is None:
            return ActionResult(success=True, message=f"Scene: {label}. No active round.")
        return ActionResult(
            success=True, message=f"Scene: {label}. Round {rnd.round_number} ({rnd.mode})."
        )
