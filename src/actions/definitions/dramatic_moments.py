"""Dramatic-moment suggestion confirm/dismiss actions (#2183).

Bridges the GM-facing ``GMPrompt`` inbox (Task 3's
``resolve_dramatic_moment_suggestion``) to a shared web+telnet dispatch seam.

Both actions are **account-authorized** (mirroring ``actions/definitions/events.py``'s
``_HostLifecycleAction``) — a GM confirming/dismissing a suggestion from the web may
have no puppeted character at all, so they take an ``account`` kwarg and accept
``actor=None`` through ``action.run()``. The GM gate mirrors
``world.scenes.permissions.IsSceneGMOrOwnerOrStaff`` /
``SceneListSerializer.get_viewer_can_gm``: staff, or ``scene.is_gm(account)``, or
``scene.is_owner(account)`` — reusing ``Scene``'s own predicates directly since actions
have no ``request`` to hand a DRF permission class.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Number, Record, Target, sent_as
from actions.inputs.shapes import NamedRow, RealPerson
from actions.kwarg_parsing import acting_account
from actions.prerequisites import Prerequisite
from actions.types import ActionResult, TargetType
from world.gm.constants import GMLevel
from world.magic.exceptions import (
    DramaticMomentCapExceeded,
    DramaticMomentSuggestionAlreadyResolved,
    DramaticMomentSuggestionWrongKind,
    EndorsementValidationError,
)
from world.magic.models import Resonance
from world.magic.models.dramatic_moment import DramaticMomentType

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.gm.models import GMPrompt
    from world.scenes.models import Scene

_MSG_WHICH_SUGGESTION = "Which suggestion? Provide a suggestion id."
_MSG_GM_ONLY = "Only the scene's GM, owner, or staff may resolve dramatic-moment suggestions."
_RESOLVE_EXCEPTIONS = (
    EndorsementValidationError,
    DramaticMomentCapExceeded,
    DramaticMomentSuggestionAlreadyResolved,
    DramaticMomentSuggestionWrongKind,
)


def _suggestion_or_none(suggestion_id: Any) -> GMPrompt | None:
    from world.gm.constants import GMPromptKind  # noqa: PLC0415
    from world.gm.models import GMPrompt  # noqa: PLC0415

    if suggestion_id is None:
        return None
    try:
        # #4101 fix round 1: GMPrompt also carries narration kinds now, each
        # addressed to one specific GM -- without this filter a scene GM/owner/
        # staff could confirm/dismiss another GM's own narration prompt by id,
        # since _account_can_gm_scene gates on the SCENE, not on addressed_to.
        return GMPrompt.objects.select_related("scene", "moment_type", "character_sheet").get(
            pk=int(suggestion_id), kind=GMPromptKind.DRAMATIC_MOMENT
        )
    except (GMPrompt.DoesNotExist, ValueError, TypeError):
        return None


def _account_can_gm_scene(account: AccountDB | None, scene: Scene | None) -> bool:
    """Mirror ``IsSceneGMOrOwnerOrStaff`` / ``SceneListSerializer.get_viewer_can_gm``."""
    if account is None or scene is None:
        return False
    return bool(account.is_staff or scene.is_gm(account) or scene.is_owner(account))


def _resolve_suggestion(
    *, suggestion_id: Any, account: AccountDB | None, confirm: bool
) -> ActionResult:
    """Shared confirm/dismiss body — both Actions below wrap this with their own ``confirm``."""
    from world.magic.services.gain import resolve_dramatic_moment_suggestion  # noqa: PLC0415

    suggestion = _suggestion_or_none(suggestion_id)
    if suggestion is None:
        return ActionResult(success=False, message=_MSG_WHICH_SUGGESTION)
    if not _account_can_gm_scene(account, suggestion.scene):
        return ActionResult(success=False, message=_MSG_GM_ONLY)

    try:
        resolve_dramatic_moment_suggestion(suggestion, resolver=account, confirm=confirm)
    except _RESOLVE_EXCEPTIONS as exc:
        return ActionResult(success=False, message=exc.user_message)

    verb = "confirm" if confirm else "dismiss"
    return ActionResult(
        success=True,
        message=f"You {verb} the '{suggestion.moment_type.label}' dramatic-moment suggestion.",
        data={"suggestion_id": suggestion.pk, "status": suggestion.status},
    )


@dataclass
class _DramaticMomentSuggestionActionBase(Action):
    """Shared account-authorized shape for the confirm/dismiss verbs."""

    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return []


@dataclass
class ConfirmDramaticMomentSuggestionAction(_DramaticMomentSuggestionActionBase):
    """GM confirms a PENDING suggestion, minting a real DramaticMomentTag (#2183).

    Expects kwargs: ``suggestion_id`` (int), ``account`` (AccountDB — the resolver; the actor's
    own account outranks it).
    """

    key: str = "confirm_dramatic_moment_suggestion"
    name: str = "Confirm Dramatic Moment Suggestion"
    icon: str = "check"

    inputs: ClassVar[dict[str, InputKind]] = {
        "suggestion": sent_as("suggestion_id", Number(minimum=1))
    }

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _resolve_suggestion(
            suggestion_id=kwargs.get("suggestion_id"),
            account=acting_account(actor, kwargs),
            confirm=True,
        )


@dataclass
class DismissDramaticMomentSuggestionAction(_DramaticMomentSuggestionActionBase):
    """GM dismisses a PENDING suggestion, closing it out with no tag (#2183).

    Expects kwargs: ``suggestion_id`` (int), ``account`` (AccountDB — the resolver; the actor's
    own account outranks it).
    """

    key: str = "dismiss_dramatic_moment_suggestion"
    name: str = "Dismiss Dramatic Moment Suggestion"
    icon: str = "x"

    inputs: ClassVar[dict[str, InputKind]] = {
        "suggestion": sent_as("suggestion_id", Number(minimum=1))
    }

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _resolve_suggestion(
            suggestion_id=kwargs.get("suggestion_id"),
            account=acting_account(actor, kwargs),
            confirm=False,
        )


@dataclass
class DismissGMPromptAction(_DramaticMomentSuggestionActionBase):
    """The addressed GM dismisses a narration prompt; its defaults go out (#4101).

    Expects kwargs: ``prompt_id`` (int), ``account`` (AccountDB -- must be the
    prompt's own ``addressed_to``, or staff). Unlike the dramatic-moment
    confirm/dismiss actions above (scene-GM/owner/staff gated), a narration
    prompt is addressed to one specific GM -- only that GM may close it, with
    a staff bypass (ruling R9-2, #4101 fix round 2) matching
    ``narration_prompt_for``'s own gate, which lets staff narrate the same
    prompt. The bypass check lives here, in the action's own authorization
    gate -- never in the view, which is dispatch plumbing only.
    """

    key: str = "dismiss_gm_prompt"
    name: str = "Dismiss GM Prompt"
    icon: str = "x"

    inputs: ClassVar[dict[str, InputKind]] = {"prompt": sent_as("prompt_id", Number(minimum=1))}

    def execute(self, actor, context=None, **kwargs: Any) -> ActionResult:
        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from world.gm.exceptions import GMPromptError  # noqa: PLC0415
        from world.gm.models import GMPrompt  # noqa: PLC0415
        from world.gm.prompt_services import dismiss_gm_prompt  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        prompt = GMPrompt.objects.filter(pk=kwargs.get("prompt_id")).first()
        if prompt is None or account is None:
            return ActionResult(success=False, message="That prompt is not addressed to you.")
        if not is_staff_observer(account) and prompt.addressed_to_id != account.pk:
            return ActionResult(success=False, message="That prompt is not addressed to you.")
        try:
            dismiss_gm_prompt(prompt, resolver=account)
        except GMPromptError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message="Dismissed. The authored text goes out on its own.",
            data={"prompt_id": prompt.pk},
        )


def _active_scene_here(actor: ObjectDB | None) -> Scene | None:  # noqa: OBJECTDB_PARAM - the actor
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    return None if actor is None else get_active_scene(actor.location)


def _moment_types(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return DramaticMomentType.objects.all()


def _resonances(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return Resonance.objects.all()


_MSG_NO_SCENE = "There is no active scene here."
_MSG_NOT_LOGGED_IN = "You must be logged in to do that."


def _scene_and_account(
    actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character
    kwargs: dict[str, Any],
    refusal: str,
) -> tuple[Scene | None, AccountDB | None, ActionResult | None]:
    """The scene here and the account that may work it, or the refusal.

    The account is the actor's own. Only the scene's GM, owner or staff pass; ``refusal`` is the
    line a player who is none of those is told, naming what they could not do.
    """
    scene = _active_scene_here(actor)
    if scene is None:
        return None, None, ActionResult(success=False, message=_MSG_NO_SCENE)
    account = acting_account(actor, kwargs)
    if account is None:
        return None, None, ActionResult(success=False, message=_MSG_NOT_LOGGED_IN)
    if not _account_can_gm_scene(account, scene):
        return None, None, ActionResult(success=False, message=refusal)
    return scene, account, None


@dataclass
class ListMomentSuggestionsAction(_DramaticMomentSuggestionActionBase):
    """List the PENDING dramatic-moment suggestions for the active scene here (``moment``).

    Reads through ``visible_prompts_for``, the one visibility source every GM-prompt listing
    reads: a GM who muted the dramatic-moment group sees what the web sees, and a player who is
    no GM of the scene sees an empty queue, never a line naming who may look (#4101, #2183).
    Each row names its subject as the web queue does (``prompt_subject_names``, ruling RF-2).
    """

    key: str = "list_dramatic_moment_suggestions"
    name: str = "Dramatic Moment Suggestions"
    icon: str = "list"

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.constants import GMPromptKind  # noqa: PLC0415
        from world.gm.prompt_services import (  # noqa: PLC0415
            prompt_subject_names,
            visible_prompts_for,
        )

        scene = _active_scene_here(actor)
        if actor is None or scene is None:
            return ActionResult(success=False, message=_MSG_NO_SCENE)
        account = acting_account(actor, kwargs)
        suggestions = list(
            visible_prompts_for(account, scene=scene).filter(kind=GMPromptKind.DRAMATIC_MOMENT)
        )
        if not suggestions:
            return ActionResult(
                success=True, message="No pending dramatic-moment suggestions in this scene."
            )
        lines = ["|wPending dramatic-moment suggestions:|n"]
        # A co-owner of the scene reads this list too, and may not know who is behind a mask.
        names = prompt_subject_names(suggestions, account, viewer_sheet=actor.character_sheet)
        lines.extend(
            f"  #{suggestion.pk}: {suggestion.moment_type.label} — {names[suggestion.pk] or '?'} "
            f"(success level {suggestion.success_level})"
            for suggestion in suggestions
        )
        lines.append("\nUse: moment confirm <id> / moment dismiss <id>")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListDramaticMomentTypesAction(_DramaticMomentSuggestionActionBase):
    """List the dramatic-moment types a GM may tag with (``moment tag list``)."""

    key: str = "list_dramatic_moment_types"
    name: str = "Dramatic Moment Types"
    icon: str = "list"

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        _scene, _account, refused = _scene_and_account(
            actor,
            kwargs,
            "Only the scene's GM, owner, or staff may list dramatic-moment types.",
        )
        if refused is not None:
            return refused
        types = list(DramaticMomentType.objects.select_related("resonance").order_by("label"))
        if not types:
            return ActionResult(success=True, message="No dramatic-moment types are defined.")
        lines = ["|wAvailable dramatic-moment types:|n"]
        # A type with no resonance grants the character's own (#4323).
        lines.extend(
            f"  {mt.label} — {mt.resonance.name if mt.resonance else 'their own resonance'}"
            f" ({mt.resonance_amount})"
            for mt in types
        )
        lines.append("\nUse: moment tag <character>=<type>")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class TagDramaticMomentAction(_DramaticMomentSuggestionActionBase):
    """A GM tags a character's dramatic moment (``moment tag <character>=<type>``).

    Inputs: ``target`` (the character, by the real name a GM tool finds), ``moment_type`` and
    ``resonance`` (the manual-GM fallback, for a flashy moment with no technique behind it; a
    technique-driven entrance resolves its own resonance from the woven thread and needs none).
    The service decides who may name a resonance, whom nobody may tag and whether the payer is
    too worn: the same rules the web endpoint meets.
    """

    key: str = "tag_dramatic_moment"
    name: str = "Tag Dramatic Moment"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(RealPerson(GMLevel.STARTING)),
        "moment_type": Record(
            NamedRow(DramaticMomentType, _moment_types, name_field="label"), label="moment"
        ),
        "resonance": Record(NamedRow(Resonance, _resonances), optional=True),
    }

    def execute(
        self,
        actor: ObjectDB | None,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.gain import create_dramatic_moment_tag  # noqa: PLC0415
        from world.scenes.services import sheet_is_in_scene  # noqa: PLC0415

        scene, account, refused = _scene_and_account(
            actor,
            kwargs,
            "Only the scene's GM, owner, or staff may tag dramatic moments.",
        )
        if refused is not None or scene is None or account is None or actor is None:
            return refused or ActionResult(success=False, message=_MSG_NO_SCENE)
        person = kwargs["target"]
        sheet = person.character.character_sheet
        if not account.is_staff and not sheet_is_in_scene(sheet, scene):
            return ActionResult(success=False, message="That character is not part of this scene.")
        moment_type = kwargs["moment_type"]
        resonance = kwargs.get("resonance")
        try:
            tag = create_dramatic_moment_tag(
                character_sheet=sheet,
                moment_type=moment_type,
                tagged_by=account,
                scene=scene,
                resonance=resonance,
            )
        except (DramaticMomentCapExceeded, EndorsementValidationError) as exc:
            return ActionResult(success=False, message=exc.user_message)
        shown = person.character.get_display_name(actor)
        return ActionResult(
            success=True,
            message=_tag_result_line(shown, moment_type, tag, named=resonance is not None),
            data={"tag_id": tag.pk},
        )


def _tag_result_line(
    target_key: str, moment_type: DramaticMomentType, tag: Any, *, named: bool
) -> str:
    """What actually happened: renown always, resonance only if one was paid.

    ``named`` is true when the tagger named a resonance: the line then never claims none
    was named. A tag its payer was too worn to pay is refused before this runs, with its
    own line, so a missing resonance here means none resolved or the amount was 0.
    """
    granted = tag.resonance_grants.first()
    label = moment_type.label
    if granted is not None:
        return (
            f"You tagged {target_key} with '{label}'. "
            f"{granted.amount} {granted.resonance.name} and renown awarded."
        )
    if named:
        return f"You tagged {target_key} with '{label}'. Renown awarded; no resonance paid."
    return (
        f"You tagged {target_key} with '{label}'. Renown awarded; no resonance "
        "resolved (no technique behind it, and none named)."
    )
