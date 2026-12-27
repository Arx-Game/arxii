"""Reaction/favorite REGISTRY actions — the ``action.run()`` seam for the
three "upvote an interaction" surfaces (#1341).

Shared by telnet (``CmdReact``) and the web viewsets. The toggle actions wrap
``world.scenes.reaction_toggle_services``; ``ReactToWindowAction`` wraps the
existing ``react_to_window`` / ``react_to_interaction`` services, picking the
lazy-open path for ``lazy_open`` kinds with no existing window.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError as DjangoValidationError

from actions.base import Action
from actions.definitions.endorsements import NO_SCENE_LINE, PoseEndorseAction
from actions.inputs.kinds import InputKind, Number, Target, Text
from actions.inputs.shapes import PersonSeen
from actions.types import ActionResult, TargetType
from world.scenes.constants import ReactionWindowKind

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class ToggleFavoriteAction(Action):
    """Toggle a private bookmark (favorite) on one interaction."""

    key: str = "toggle_interaction_favorite"
    name: str = "Favorite"
    icon: str = "star"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.reaction_toggle_services import (  # noqa: PLC0415
            toggle_interaction_favorite,
        )

        interaction = kwargs.get("interaction")
        # The sheet check has to precede the attribute access it guards: reading
        # roster_entry_or_none first made `sheet is None` unreachable.
        sheet = actor.character_sheet
        roster_entry = sheet.roster_entry_or_none if sheet is not None else None
        if roster_entry is None:
            return ActionResult(
                success=False, message="Only a character on the roster can favorite a pose."
            )
        created, _favorite = toggle_interaction_favorite(
            interaction=interaction, roster_entry=roster_entry
        )
        if created:
            return ActionResult(success=True, message="Favorited.")
        return ActionResult(success=True, message="Favorite removed.")


@dataclass
class ToggleReactionAction(Action):
    """Toggle an emoji reaction on one interaction."""

    key: str = "toggle_interaction_reaction"
    name: str = "React"
    icon: str = "emoji"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.roster.selectors import get_account_for_character  # noqa: PLC0415
        from world.scenes.reaction_toggle_services import (  # noqa: PLC0415
            toggle_interaction_reaction,
        )

        interaction = kwargs.get("interaction")
        emoji = kwargs.get("emoji")
        account = get_account_for_character(actor)
        if account is None:
            return ActionResult(success=False, message="You have no account to react with.")
        created, _reaction = toggle_interaction_reaction(
            interaction=interaction, account=account, emoji=emoji
        )
        if created:
            return ActionResult(success=True, message=f"Reacted {emoji}.")
        return ActionResult(success=True, message=f"Removed your {emoji} reaction.")


@dataclass
class ReactToWindowAction(Action):
    """React to a reaction-window event on one interaction.

    Routes to ``react_to_interaction`` (lazy-open kinds, e.g. kudos) or
    ``react_to_window`` (an already-open window). ``ValidationError`` from the
    service (window closed, not a participant, didn't witness, self-reaction,
    bad choice, already reacted) is surfaced as a failure ``ActionResult``.
    """

    key: str = "react_to_window"
    name: str = "React to Moment"
    icon: str = "sparkles"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.reaction_models import ReactionWindow  # noqa: PLC0415
        from world.scenes.reaction_services import (  # noqa: PLC0415
            get_reaction_kind,
            react_to_interaction,
            react_to_window,
        )

        interaction = kwargs.get("interaction")
        kind = kwargs.get("kind")
        choice = kwargs.get("choice")
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message="You have no persona to react with.")
        # Reacting is an IC act: attribute it to the face the actor currently
        # presents, never the primary directly (alt-leak, #981).
        persona = active_persona_for_sheet(sheet)

        try:
            config = get_reaction_kind(kind)
        except DjangoValidationError:
            return ActionResult(success=False, message=f"Unknown reaction kind '{kind}'.")

        existing = ReactionWindow.objects.filter(interaction=interaction, kind=kind).first()

        # Default the choice for kinds with a single static option (e.g. kudos).
        # Multi-choice kinds (entrance: the poser's resonances) require an
        # explicit choice — react_to_window will reject an empty/None choice.
        if choice is None and config.lazy_open:
            placeholder = ReactionWindow(
                interaction=interaction,
                kind=kind,
                scene=interaction.scene,
                timestamp=interaction.timestamp,
            )
            choices = config.choices_for(placeholder)
            if len(choices) == 1:
                choice = choices[0].slug

        try:
            if existing is None and config.lazy_open:
                reaction = react_to_interaction(
                    interaction=interaction,
                    kind=kind,
                    reactor_persona=persona,
                    choice=choice,
                )
            else:
                if existing is None:
                    return ActionResult(
                        success=False,
                        message="That kind of moment can't be started from a reaction.",
                    )
                reaction = react_to_window(
                    window=existing,
                    reactor_persona=persona,
                    choice=choice,
                )
        except DjangoValidationError as exc:
            messages = exc.messages if hasattr(exc, "messages") else ["You cannot react to that."]
            return ActionResult(success=False, message=" ".join(messages))
        return ActionResult(
            success=True,
            message="Reaction recorded.",
            data={"reaction_id": reaction.pk},
        )


# -- the telnet verbs of ``react`` (#5350) ----------------------------------------------------
#
# A typed line names a face and, with ``pose=N``, which of that face's poses (the numbers
# ``endorse poses`` lists, the first when none is typed). The web names the interaction itself and
# calls the three actions above.

# Whose pose: a person here, by the face worn or the face named.
_FACE = Target(PersonSeen())
_POSE_NUMBER = Number(minimum=1, optional=True)


def _pose_of(actor: ObjectDB, kwargs: dict[str, Any]) -> Any:
    """The interaction a typed line names, or the failed result that says why not."""
    found = PoseEndorseAction._typed_pose(actor, kwargs)  # noqa: SLF001 - the one pose lookup
    return found if isinstance(found, ActionResult) else found[0]


@dataclass
class FavoritePoseAction(Action):
    """Toggle a favorite on one of a face's poses in the running scene."""

    key: str = "favorite_pose"
    name: str = "Favorite a Pose"
    icon: str = "star"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"face": _FACE, "pose": _POSE_NUMBER}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        interaction = _pose_of(actor, kwargs)
        if isinstance(interaction, ActionResult):
            return interaction
        return ToggleFavoriteAction().execute(actor, context, interaction=interaction)


@dataclass
class EmojiPoseAction(Action):
    """Toggle an emoji reaction on one of a face's poses in the running scene."""

    key: str = "emoji_pose"
    name: str = "React to a Pose"
    icon: str = "emoji"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "face": _FACE,
        "pose": _POSE_NUMBER,
        "emoji": Text(),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        interaction = _pose_of(actor, kwargs)
        if isinstance(interaction, ActionResult):
            return interaction
        return ToggleReactionAction().execute(
            actor, context, interaction=interaction, emoji=kwargs["emoji"].strip()
        )


@dataclass
class ReactToPoseAction(Action):
    """React to a moment (a kind of reaction window) on one of a face's poses. Kudos need no
    choice; an entrance takes the resonance's name as its choice. One class for each kind, as a
    form cannot carry the kind."""

    key: str = "react_to_pose"
    name: str = "React to a Moment"
    icon: str = "sparkles"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    window_kind: ClassVar[str] = ""
    inputs: ClassVar[dict[str, InputKind]] = {
        "face": _FACE,
        "pose": _POSE_NUMBER,
        "choice": Text(optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.models import Resonance  # noqa: PLC0415

        interaction = _pose_of(actor, kwargs)
        if isinstance(interaction, ActionResult):
            return interaction
        choice = (kwargs.get("choice") or "").strip() or None
        # An entrance's choice is a resonance, typed by the name players know and carried as the
        # number the service reads; every other kind's choice is passed as typed.
        if self.window_kind == ReactionWindowKind.ENTRANCE and choice is not None:
            resonance = Resonance.objects.filter(name__iexact=choice).first()
            if resonance is None:
                return ActionResult(success=False, message=f"No resonance called '{choice}'.")
            choice = str(resonance.pk)
        return ReactToWindowAction().execute(
            actor, context, interaction=interaction, kind=self.window_kind, choice=choice
        )


@dataclass
class ReactEntranceAction(ReactToPoseAction):
    """React to the entrance a pose made, choosing a resonance."""

    key: str = "react_entrance"
    name: str = "React to an Entrance"
    window_kind: ClassVar[str] = ReactionWindowKind.ENTRANCE


@dataclass
class ReactKudosAction(ReactToPoseAction):
    """Give kudos on a pose."""

    key: str = "react_kudos"
    name: str = "Give Kudos"
    window_kind: ClassVar[str] = ReactionWindowKind.KUDOS


@dataclass
class ReactSpreadAssistAction(ReactToPoseAction):
    """Acclaim a telling."""

    key: str = "react_spread_assist"
    name: str = "Acclaim the Telling"
    window_kind: ClassVar[str] = ReactionWindowKind.SPREAD_ASSIST


@dataclass
class ReactWitnessAction(ReactToPoseAction):
    """React to a public act you witnessed."""

    key: str = "react_witness"
    name: str = "Witness a Public Act"
    window_kind: ClassVar[str] = ReactionWindowKind.WITNESS


@dataclass
class ListReactionWindowsAction(Action):
    """The open reactable events in the running scene, with the choices each offers. A
    listing."""

    key: str = "list_reaction_windows"
    name: str = "Open Reactable Events"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.reaction_models import ReactionWindow  # noqa: PLC0415
        from world.scenes.reaction_services import get_reaction_kind  # noqa: PLC0415

        scene = get_active_scene(actor.location)
        if scene is None:
            return ActionResult(success=False, message=NO_SCENE_LINE)
        windows = list(
            ReactionWindow.objects.filter(scene=scene, settled_at__isnull=True)
            .select_related("interaction__persona")
            .order_by("-opened_at")
        )
        if not windows:
            return ActionResult(success=True, message="Nothing in this scene is open to react to.")
        lines = ["You can react to these in this scene:"]
        for window in windows:
            try:
                chips = ", ".join(
                    c.label for c in get_reaction_kind(window.kind).choices_for(window)
                )
            except DjangoValidationError:
                chips = "(unknown)"
            lines.append(f"  #{window.kind} {window.interaction.content or ''}  choices: {chips}")
        lines.append("\nUse: react <kind> <char> [pose=N] [choice=<choice>]")
        return ActionResult(success=True, message="\n".join(lines))
