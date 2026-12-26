"""Actions for resonance-gain endorsements (Spec C §2.2 / §2.3 / #1152, #1340)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.magic_shapes import AnyResonance
from actions.inputs.kinds import Flag, InputKind, Number, Record, Target
from actions.inputs.shapes import PersonSeen, label_of
from actions.types import ActionContext, ActionResult, PersonInput, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona, Scene

_POSE_PREVIEW_MAX_CHARS = 200
_PREVIEW_LEN = 80
NO_SHEET_LINE = "You have no character sheet."
NO_SCENE_LINE = "There is no active scene here."

# Whose pose, entry or style: a person here, by the face worn or the face named.
_FACE = Target(PersonSeen())
# The three endorsing actions are also reached by the REST create views, which name the pose, or
# the sheet and the scene, by row: there no face is typed, and a typed line always names one
# (its forms place ``<face>``).
_FACE_OR_ROW = Target(PersonSeen(), optional=True)
# Which resonance: by name, held or not; the endorsement rules say whether it counts.
_RESONANCE = Record(AnyResonance(), optional=True, kwarg_for_web="resonance_id")
# A pose's number as ``endorse poses`` lists it, typed ``pose=N``.
_POSE_NUMBER = Number(minimum=1, optional=True)


def _scene_and_sheet(actor: ObjectDB) -> tuple[Scene, CharacterSheet] | str:
    """The scene running in the actor's room and her sheet, or the line that refuses."""
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return NO_SHEET_LINE
    scene = get_active_scene(actor.location)
    if scene is None:
        return NO_SCENE_LINE
    return scene, sheet


def _face_of(person: PersonInput) -> Persona:
    """The face the actor named: poses and picks belong to one face (#5403)."""
    return person.persona


def _endorsee_of(
    actor: ObjectDB, kwargs: dict[str, Any]
) -> tuple[CharacterSheet, Scene, Persona | None, ObjectDB] | ActionResult:
    """Whose entry or style is endorsed, in which scene: the face a typed line names and the
    scene running in the actor's room, or the sheet and scene the REST create names by row.
    The last is the character, who is named in the reply."""
    person: PersonInput | None = kwargs.get("face")
    if person is not None:
        found = _scene_and_sheet(actor)
        if isinstance(found, str):
            return ActionResult(success=False, message=found)
        return person.character.character_sheet, found[0], _face_of(person), person.character
    endorsee_sheet = kwargs.get("endorsee_sheet")
    scene = kwargs.get("scene")
    if endorsee_sheet is None:
        return ActionResult(success=False, message="Who are you endorsing?")
    if scene is None:
        return ActionResult(success=False, message="Which scene?")
    return endorsee_sheet, scene, kwargs.get("endorsee_persona"), endorsee_sheet.character


def _numbered(poses: list[tuple[int, Any]]) -> str:
    return ", ".join(f"#{n}" for n, _ in poses)


@dataclass
class ListEndorseablePosesAction(Action):
    """List the poses of one face in the running scene that the actor may endorse, with their
    stable numbers (``endorse poses <char>``). A listing: it writes nothing."""

    key: str = "list_endorseable_poses"
    name: str = "Endorseable Poses"
    icon: str = "list"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"face": _FACE}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.gain import get_endorseable_poses_in_scene  # noqa: PLC0415
        from world.scenes.name_search import worn_persona_of_sheet  # noqa: PLC0415

        person: PersonInput = kwargs["face"]
        found = _scene_and_sheet(actor)
        if isinstance(found, str):
            return ActionResult(success=False, message=found)
        scene, sheet = found
        face = _face_of(person)
        poses = get_endorseable_poses_in_scene(sheet, face, scene)
        if not poses:
            return ActionResult(
                success=True,
                message=(f"You can see no pose by {label_of(person)} here that you can endorse."),
            )
        # The face worn is described as the room sees it; any other by its own name.
        owner = face.character_sheet
        persona_name = (
            owner.character.get_display_name(actor)
            if worn_persona_of_sheet(owner) == face
            else face.name
        )
        lines = [f"Poses by {persona_name} that you can endorse in this scene:"]
        for n, interaction in poses:
            content = interaction.content or ""
            preview = content[:_PREVIEW_LEN] + ("..." if len(content) > _PREVIEW_LEN else "")
            lines.append(f"  #{n}: {preview}")
        lines.append("\nUse: endorse pose <char> pose=N resonance=<name>")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class PoseEndorseAction(Action):
    """Endorse a peer's RP pose for resonance gain (settles at weekly pot).

    Two-phase to prevent targeting the wrong pose:
    - ``confirm=False`` (default): preview mode — returns the pose text so the
      endorser can confirm they have the right one. No DB row is written. A pick on a pose
      that named no resonance (#5327) skips the preview: it only waits for the poser and is
      easy to change or withdraw.
    - ``confirm=True``: commit — creates the PoseEndorsement row.

    inputs:
        face: whose pose; ``pose`` is its number as ``endorse poses`` lists it (the first when
            none is typed)
        resonance: which resonance to award; optional when the pose's author reached for one
            (#5308), which is then the resonance awarded
        confirm: False = preview, True = commit (the ``/confirm`` switch)

    kwargs:
        interaction: Interaction -- the pose row itself, as the REST create names it, in place
            of ``face`` and ``pose``

    An endorser who types the command again with another resonance, on a pose she already has
    a pick waiting for the poser on, changes it.

    On a pose that named no resonance the pick waits for the poser to accept it (#5327), and
    the reply says it pays only if she does.
    """

    key: str = "endorse_pose"
    name: str = "Endorse Pose"
    icon: str = "heart"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {
        "face": _FACE_OR_ROW,
        "pose": _POSE_NUMBER,
        "resonance": _RESONANCE,
        "confirm": Flag(),
    }

    @staticmethod
    def _typed_pose(actor: ObjectDB, kwargs: dict[str, Any]) -> tuple[Any, int] | ActionResult:
        """The pose a typed line names: ``face``'s poses in the running scene, numbered as
        ``endorse poses`` lists them, the first when no number is typed."""
        from world.magic.services.gain import get_endorseable_poses_in_scene  # noqa: PLC0415

        person: PersonInput = kwargs["face"]
        found = _scene_and_sheet(actor)
        if isinstance(found, str):
            return ActionResult(success=False, message=found)
        scene, sheet = found
        poses = get_endorseable_poses_in_scene(sheet, _face_of(person), scene)
        if not poses:
            return ActionResult(
                success=False,
                message=(f"You can see no pose by {label_of(person)} here that you can endorse."),
            )
        number = kwargs.get("pose") or 1
        interaction = dict(poses).get(number)
        if interaction is None:
            return ActionResult(
                success=False,
                message=(
                    f"No visible pose #{number} from {label_of(person)}. "
                    f"Available: {_numbered(poses)}"
                ),
            )
        return interaction, number

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import EndorsementValidationError  # noqa: PLC0415
        from world.magic.services.gain import create_pose_endorsement  # noqa: PLC0415

        resonance = kwargs.get("resonance")
        confirm = kwargs.get("confirm", False)
        # A typed line names a face and a number; the REST create names the pose row itself.
        # Only a typed line changes a pick already waiting: the REST create refuses a repeat.
        interaction = kwargs.get("interaction")
        number = kwargs.get("pose")
        typed = interaction is None and kwargs.get("face") is not None
        if typed:
            found = self._typed_pose(actor, kwargs)
            if isinstance(found, ActionResult):
                return found
            interaction, number = found
        if interaction is None:
            return ActionResult(
                success=False,
                message="Which pose? (endorse pose <char> [pose=N] resonance=<name>)",
            )
        reach = interaction.cached_resonance_reach
        if reach is not None:
            resonance = reach.resonance
        if resonance is None:
            return ActionResult(
                success=False,
                message="Which resonance? (endorse pose <char> resonance=<name>)",
            )

        # A pick on a pose that named no resonance only waits for the poser, and typing the
        # command again with another resonance changes it, so it commits without a preview.
        waits_for_poser = interaction.cached_resonance_reach is None
        if not confirm and not waits_for_poser:
            return self._preview_result(interaction, resonance)

        sheet = actor.sheet_data
        if typed:
            changed = self._change_waiting_pick(sheet, interaction, resonance, number)
            if changed is not None:
                return changed
        try:
            endorsement = create_pose_endorsement(sheet, interaction, resonance)
        except EndorsementValidationError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=self._endorsed_line(endorsement, number),
            data={"endorsement": endorsement},
        )

    @staticmethod
    def _preview_result(interaction: Any, resonance: Any) -> ActionResult:
        """What the endorser reads before she commits: the pose, cut to a short preview."""
        author = interaction.persona.name if interaction.persona else "Unknown"
        content = interaction.content or ""
        preview = content[:_POSE_PREVIEW_MAX_CHARS] + (
            "..." if len(content) > _POSE_PREVIEW_MAX_CHARS else ""
        )
        return ActionResult(
            success=True,
            message=(
                f"You are about to endorse this pose by {author} "
                f"for {resonance.name}:\n\n"
                f"  {preview}\n\n"
                "To endorse it, type the same command again with /confirm."
            ),
            data={"preview": True},
        )

    @staticmethod
    def _poser_name(interaction: Any) -> str:
        return interaction.persona.name if interaction.persona else "the poser"

    @staticmethod
    def _pose_words(who: str, number: int | None) -> str:
        """ "Brannoc's pose #1", or "Brannoc's pose" when no number is known."""
        return f"{who}'s pose" if number is None else f"{who}'s pose #{number}"

    def _endorsed_line(self, endorsement: Any, number: int | None) -> str:
        """What the endorser reads. A pick that waits for the poser says it pays only if she
        accepts; one on a pose that named its own resonance counts toward the weekly pot."""
        resonance = endorsement.resonance
        if not endorsement.awaiting_acceptance:
            return (
                f"You endorse the pose for {resonance.name}. It will count toward the weekly pot."
            )
        who = self._poser_name(endorsement.interaction)
        return (
            f"You endorse {self._pose_words(who, number)} with {resonance.name}. "
            f"It pays only if {who} accepts."
        )

    def _change_waiting_pick(
        self, sheet: Any, interaction: Any, resonance: Any, number: int | None
    ) -> ActionResult | None:
        """Change the pick this endorser already made on the pose, when one waits for the poser.

        Typing the endorse command again with another resonance swaps the pick. None when she
        has no waiting pick on the pose, so the caller endorses as usual (and a confirmed
        endorsement answers "Already endorsed this pose").
        """
        from world.magic.exceptions import EndorsementValidationError  # noqa: PLC0415
        from world.magic.models import PoseEndorsement  # noqa: PLC0415
        from world.magic.services.gain import (  # noqa: PLC0415
            change_pose_endorsement,
            player_of_sheet,
        )

        existing = PoseEndorsement.objects.filter(
            endorser_sheet=sheet,
            interaction=interaction,
            awaiting_acceptance=True,
            settled_at__isnull=True,
        ).first()
        if existing is None:
            return None
        before = existing.resonance
        who = self._poser_name(interaction)
        if before.pk == resonance.pk:
            return ActionResult(
                success=True,
                message=(
                    f"Your pick on {self._pose_words(who, number)} is already {resonance.name}. "
                    f"It pays only if {who} accepts."
                ),
                data={"endorsement": existing},
            )
        account = player_of_sheet(sheet)
        try:
            changed = change_pose_endorsement(existing, resonance, account)
        except EndorsementValidationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"You change your pick on {self._pose_words(who, number)} from {before.name} "
                f"to {resonance.name}. It pays only if {who} accepts."
            ),
            data={"endorsement": changed},
        )


@dataclass
class AnswerPoseProposalAction(Action):
    """Accept or decline the resonance a witness proposed on a pose (#5327).

    The poser, the scene's GM and staff may answer. Accepting lets the weekly settlement pay the
    pick; declining deletes it, and it pays nothing. Telnet reaches this through
    ``endorse accept`` and ``endorse decline``.

    inputs:
        face: who proposed; ``pose`` is the number of the actor's own pose it sits on. The pick
            is named by who proposed it and on which pose, so two waiting picks are never
            confused; with no number, a lone pick from the face is the one
        accept: True to accept, False to decline (the ``/decline`` switch turns it off)
    """

    key: str = "answer_pose_proposal"
    name: str = "Answer Pose Proposal"
    icon: str = "check"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"face": _FACE, "pose": _POSE_NUMBER}

    # Whether this action accepts; the decline action sets it False.
    accepts: ClassVar[bool] = True

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import EndorsementValidationError  # noqa: PLC0415
        from world.magic.services.gain import (  # noqa: PLC0415
            accept_pose_proposal,
            decline_pose_proposal,
            player_of_sheet,
            waiting_picks_from,
        )
        from world.scenes.name_search import worn_persona_of_sheet  # noqa: PLC0415

        person: PersonInput = kwargs["face"]
        found = _scene_and_sheet(actor)
        if isinstance(found, str):
            return ActionResult(success=False, message=found)
        scene, poser_sheet = found
        waiting = waiting_picks_from(_face_of(person), poser_sheet, scene)
        wanted = kwargs.get("pose")
        if wanted is not None:
            waiting = [pair for pair in waiting if pair[0] == wanted]
        # Pose numbers count per face (#5403), so the face the actor wears answers first.
        worn = worn_persona_of_sheet(poser_sheet)
        waiting = [p for p in waiting if p[1].interaction.persona == worn] or waiting
        if not waiting:
            return ActionResult(
                success=False,
                message=f"{label_of(person)} has no proposal waiting on that pose of yours.",
            )
        if len(waiting) > 1:
            return ActionResult(
                success=False,
                message=(
                    f"{label_of(person)} proposed on more than one pose of yours: "
                    f"{_numbered(waiting)}."
                ),
            )
        number, endorsement = waiting[0]
        account = player_of_sheet(poser_sheet)
        if account is None:
            return ActionResult(
                success=False, message="Only a played character can answer a proposal."
            )
        resonance = endorsement.resonance
        # The face the pick was made as, never the one the witness shows now (#5403).
        face = endorsement.endorser_persona
        witness = "Someone" if face is None else face.name
        pose = f"your pose #{number}"
        try:
            if self.accepts:
                answered = accept_pose_proposal(endorsement, account)
            else:
                decline_pose_proposal(endorsement, account)
                answered = None
        except EndorsementValidationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if answered is not None:
            return ActionResult(
                success=True,
                message=(
                    f"You accept {witness}'s {resonance.name} on {pose}. "
                    "It pays at the weekly settlement."
                ),
                data={"endorsement": answered},
            )
        return ActionResult(
            success=True,
            message=f"You decline {witness}'s {resonance.name} on {pose}. It pays nothing.",
        )


@dataclass
class DeclinePoseProposalAction(AnswerPoseProposalAction):
    """Decline the resonance a witness proposed on a pose: it pays nothing (#5327)."""

    key: str = "decline_pose_proposal"
    name: str = "Decline Pose Proposal"
    icon: str = "x"
    accepts: ClassVar[bool] = False


@dataclass
class WithdrawPoseEndorsementAction(Action):
    """Take back an endorsement of one's own pose pick before the weekly settlement pays it
    (#5327). Telnet reaches this through ``endorse withdraw``; the web uses DELETE on the
    endorsement.

    inputs:
        face: whose pose the actor endorsed; ``pose`` is its number as ``endorse poses`` lists
            it (the only one the actor endorsed when none is typed)
    """

    key: str = "withdraw_pose_endorsement"
    name: str = "Withdraw Pose Endorsement"
    icon: str = "undo"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"face": _FACE, "pose": _POSE_NUMBER}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import EndorsementValidationError  # noqa: PLC0415
        from world.magic.models import PoseEndorsement  # noqa: PLC0415
        from world.magic.services.gain import (  # noqa: PLC0415
            numbered_poses,
            player_of_sheet,
            withdraw_pose_endorsement,
        )

        person: PersonInput = kwargs["face"]
        found = _scene_and_sheet(actor)
        if isinstance(found, str):
            return ActionResult(success=False, message=found)
        scene, sheet = found
        face = _face_of(person)
        # Her own picks, not the poses she may read now: a pose hidden since stays withdrawable.
        mine = PoseEndorsement.objects.filter(
            endorser_sheet=sheet,
            interaction__scene=scene,
            interaction__persona=face,
            settled_at__isnull=True,
        ).select_related("resonance", "interaction__persona")
        picked = {row.interaction_id: row for row in mine}
        picks = [
            (number, picked[pose.pk])
            for number, pose in numbered_poses({face.pk}, scene)
            if pose.pk in picked
        ]
        wanted = kwargs.get("pose")
        if wanted is not None:
            picks = [pair for pair in picks if pair[0] == wanted]
        if not picks:
            return ActionResult(
                success=False,
                message=f"You have no endorsement waiting on that pose of {label_of(person)}.",
            )
        if len(picks) > 1:
            return ActionResult(
                success=False,
                message=(
                    f"You endorsed more than one pose of {label_of(person)}: "
                    f"{_numbered(picks)}. Name one."
                ),
            )
        number, endorsement = picks[0]
        account = player_of_sheet(sheet)
        if account is None:
            return ActionResult(
                success=False, message="Only a played character can withdraw a pick."
            )
        interaction = endorsement.interaction
        who = interaction.persona.name if interaction.persona else "the poser"
        resonance = endorsement.resonance
        try:
            withdraw_pose_endorsement(endorsement, account)
        except EndorsementValidationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You withdraw your {resonance.name} endorsement of {who}'s pose #{number}.",
        )


@dataclass
class SceneEntryEndorseAction(Action):
    """Endorse a peer's scene-entry pose for an immediate flat resonance grant.

    inputs:
        face: whose entry to endorse; only the face named counts (#5403)
        resonance: which resonance to award

    kwargs:
        endorsee_sheet, scene, endorsee_persona: the sheet, the scene and the face by row, as
            the REST create names them, in place of ``face``
    """

    key: str = "endorse_scene_entry"
    name: str = "Endorse Scene Entry"
    icon: str = "door-open"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"face": _FACE_OR_ROW, "resonance": _RESONANCE}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import EndorsementValidationError  # noqa: PLC0415
        from world.magic.services.gain import create_scene_entry_endorsement  # noqa: PLC0415

        target = _endorsee_of(actor, kwargs)
        if isinstance(target, ActionResult):
            return target
        endorsee_sheet, scene, face, named = target
        resonance = kwargs.get("resonance")
        if resonance is None:
            return ActionResult(success=False, message="Which resonance?")
        try:
            endorsement = create_scene_entry_endorsement(
                actor.sheet_data, endorsee_sheet, scene, resonance, face=face
            )
        except EndorsementValidationError as exc:
            return ActionResult(success=False, message=exc.user_message)

        persona_name = named.get_display_name(actor)

        return ActionResult(
            success=True,
            message=(
                f"You endorse {persona_name}'s scene entry for {resonance.name}. "
                f"{persona_name} gets the resonance right away."
            ),
            data={"endorsement": endorsement},
        )


@dataclass
class StylePresentationEndorseAction(Action):
    """Endorse a peer's outfit / motif presentation for an immediate flat resonance grant.

    inputs:
        face: whose style to endorse
        resonance: which resonance to award

    kwargs:
        endorsee_sheet, scene: the sheet and the scene by row, as the REST create names them,
            in place of ``face``
    """

    key: str = "endorse_style_presentation"
    name: str = "Endorse Style Presentation"
    icon: str = "star"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {"face": _FACE_OR_ROW, "resonance": _RESONANCE}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import EndorsementValidationError  # noqa: PLC0415
        from world.magic.services.gain import (  # noqa: PLC0415
            create_style_presentation_endorsement,
        )

        target = _endorsee_of(actor, kwargs)
        if isinstance(target, ActionResult):
            return target
        endorsee_sheet, scene, _face, named = target
        resonance = kwargs.get("resonance")
        if resonance is None:
            return ActionResult(success=False, message="Which resonance?")
        try:
            endorsement = create_style_presentation_endorsement(
                actor.sheet_data, endorsee_sheet, scene, resonance
            )
        except EndorsementValidationError as exc:
            return ActionResult(success=False, message=exc.user_message)

        persona_name = named.get_display_name(actor)

        return ActionResult(
            success=True,
            message=(
                f"You endorse {persona_name}'s style presentation for {resonance.name}. "
                f"{persona_name} gets the resonance right away."
            ),
            data={"endorsement": endorsement},
        )
