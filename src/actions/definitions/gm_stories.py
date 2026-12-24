"""GM story lifecycle actions (#1495).

These actions expose the same lifecycle seams as the web ``StoryViewSet``,
``EpisodeViewSet``, and ``BeatViewSet`` action endpoints (complete story,
resolve episode, promote episode maturity, mark a GM_MARKED beat). They are
gated to the story's Lead GM, staff, or (for marking a beat) an approved
Assistant GM Claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Model

from actions.base import Action
from actions.definitions.covenant_inputs import OwnCovenant, acting_membership
from actions.inputs.kinds import Choice, IdUnder, InputKind, Number, Record, Text, sent_as
from actions.inputs.shapes import NamedRow
from actions.types import ActionContext, ActionResult, TargetType
from commands.utils.gm_resolution import resolve_account_or_none
from world.gm.models import GMProfile
from world.societies.constants import RenownRisk
from world.stories.constants import (
    AssistantClaimStatus,
    BeatOutcome,
    GroupStoryRequestStatus,
    StoryMaturity,
)
from world.stories.exceptions import (
    GroupStoryRequestError,
    StoryError,
    StoryNotStartableError,
)
from world.stories.models import (
    AssistantGMClaim,
    Beat,
    Episode,
    GroupStoryRequest,
    Story,
)
from world.stories.permissions import beat_is_hidden_from
from world.stories.services.beats import record_gm_marked_outcome
from world.stories.services.completion import complete_story
from world.stories.services.episodes import resolve_episode, start_story
from world.stories.services.maturity import promote_episode_maturity
from world.stories.services.progress import get_active_progress_for_story

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Scene
    from world.stories.models import StakeContractActivation


_NO_GM_PERMISSION = "Only the story's Lead GM or staff may do that."
_NO_MARK_PERMISSION = (
    "Only the story's Lead GM, staff, or an approved Assistant GM may mark a beat."
)
_NO_DECLARE_PERMISSION = (
    "Only the story's Lead GM, staff, an approved Assistant GM, "
    "or this scene's GM may declare stakes."
)
_NO_PROGRESS = StoryNotStartableError.NO_PROGRESS
_NO_SUCH_BEAT = "No beat with that ID exists."
_NO_REQUEST_GM_PERMISSION = "You lack the authority to request a GM for this covenant."
_NO_CLAIM_PERMISSION = "You must have a GM profile to claim a group story request."
_NO_WITHDRAW_REQUEST_PERMISSION = "You lack the authority to withdraw this covenant's GM request."
_NO_OPEN_REQUEST = "That covenant has no open request for a GM."


def _story_for_object(instance: Story | Episode | Beat) -> Story:
    """Return the ``Story`` owning a Story, Episode, or Beat."""
    if isinstance(instance, Story):
        return instance
    if isinstance(instance, Episode):
        return instance.chapter.story
    return instance.episode.chapter.story


def _actor_is_lead_gm(account: AccountDB | None, story: Story) -> bool:
    """Return True for staff or the Lead GM of ``story.primary_table``."""
    if account is None:
        return False
    if account.is_staff:
        return True
    try:
        gm_profile = account.gm_profile
    except (GMProfile.DoesNotExist, AttributeError):
        return False
    if story.primary_table_id is None:
        return False
    return story.primary_table.gm_id == gm_profile.pk


def _actor_may_mark_beat(account: AccountDB | None, beat: Beat) -> bool:
    """Return True for staff, Lead GM, or an approved AssistantGMClaim holder."""
    story = _story_for_object(beat)
    if _actor_is_lead_gm(account, story):
        return True
    if account is None:
        return False
    try:
        gm_profile = account.gm_profile
    except (GMProfile.DoesNotExist, AttributeError):
        return False
    return AssistantGMClaim.objects.filter(
        beat=beat,
        assistant_gm=gm_profile,
        status=AssistantClaimStatus.APPROVED,
    ).exists()


def _lead_gm_deny_result(account: AccountDB | None, story: Story) -> ActionResult | None:
    """Return a permission-denied result, or ``None`` if the actor is allowed."""
    if not _actor_is_lead_gm(account, story):
        return ActionResult(success=False, message=_NO_GM_PERMISSION)
    return None


def _load_or_error[TModel: Model](
    model: type[TModel],
    pk: Any,
    *,
    missing_msg: str,
    not_found_msg: str,
) -> tuple[TModel | None, ActionResult | None]:
    """Fetch a model instance by pk, returning ``(instance, error_result)``."""
    if pk is None:
        return None, ActionResult(success=False, message=missing_msg)
    try:
        return model.objects.get(pk=pk), None
    except (model.DoesNotExist, ValueError):
        return None, ActionResult(success=False, message=not_found_msg)


def _enum_or_error(
    enum_cls: type[Any],
    value: Any,
    *,
    missing_msg: str,
    invalid_msg: str,
) -> tuple[Any | None, ActionResult | None]:
    """Parse a ``TextChoices``/``IntegerChoices`` value, returning ``(value, error_result)``."""
    if value is None:
        return None, ActionResult(success=False, message=missing_msg)
    try:
        return enum_cls(value), None
    except ValueError:
        return None, ActionResult(success=False, message=invalid_msg)


def _story_or_error(story_id: Any) -> tuple[Story | None, ActionResult | None]:
    """Fetch a ``Story`` by id, returning ``(story, error_result)``."""
    return _load_or_error(
        Story,
        story_id,
        missing_msg="A story is required.",
        not_found_msg="No story with that ID exists.",
    )


def _episode_or_error(episode_id: Any) -> tuple[Episode | None, ActionResult | None]:
    """Fetch an ``Episode`` by id, returning ``(episode, error_result)``."""
    return _load_or_error(
        Episode,
        episode_id,
        missing_msg="An episode is required.",
        not_found_msg="No episode with that ID exists.",
    )


def _group_story_request_or_error(
    request_id: Any,
) -> tuple[GroupStoryRequest | None, ActionResult | None]:
    """Fetch a ``GroupStoryRequest`` by id, returning ``(request, error_result)``."""
    return _load_or_error(
        GroupStoryRequest,
        request_id,
        missing_msg="A group story request is required.",
        not_found_msg="No group story request with that ID exists.",
    )


def _beat_or_error(beat_id: Any) -> tuple[Beat | None, ActionResult | None]:
    """Fetch a ``Beat`` by id, returning ``(beat, error_result)``."""
    return _load_or_error(
        Beat,
        beat_id,
        missing_msg="A beat is required.",
        not_found_msg=_NO_SUCH_BEAT,
    )


def _beat_refusal(account: AccountDB | None, beat: Beat, message: str) -> ActionResult:
    """Refuse *message*, or say there is no such beat when it is a Secret one the account
    may not know of (#5764)."""
    hidden = beat_is_hidden_from(account, beat)
    return ActionResult(success=False, message=_NO_SUCH_BEAT if hidden else message)


def _target_maturity_or_error(target: Any) -> tuple[StoryMaturity | None, ActionResult | None]:
    """Parse a target maturity value, returning ``(maturity, error_result)``."""
    return _enum_or_error(
        StoryMaturity,
        target,
        missing_msg="A target maturity is required.",
        invalid_msg="Invalid target maturity.",
    )


def _beat_outcome_or_error(outcome: Any) -> tuple[BeatOutcome | None, ActionResult | None]:
    """Parse a beat outcome value, returning ``(outcome, error_result)``."""
    return _enum_or_error(
        BeatOutcome,
        outcome,
        missing_msg="An outcome is required.",
        invalid_msg="Invalid beat outcome.",
    )


def _all_stories(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """Every story; the Lead GM gate runs inside each action."""
    return Story.objects.all()


def _all_episodes(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """Every episode; the Lead GM gate runs inside each action."""
    return Episode.objects.all()


# A story or an episode is typed by its number or its title. The web sends the number under
# ``story_id`` and ``episode_id``, which are the keys the bodies read.
_STORY = Record(NamedRow(Story, _all_stories, name_field="title"), wire=IdUnder("story_id"))
_EPISODE = Record(NamedRow(Episode, _all_episodes, name_field="title"), wire=IdUnder("episode_id"))


def _notes(kwargs: dict[str, Any]) -> str:
    """The GM's notes: typed ``notes=``, or ``gm_notes`` from the web."""
    return str(kwargs.get("gm_notes") or kwargs.get("notes") or "")


@dataclass
class CompleteStoryAction(Action):
    """Explicitly conclude a story."""

    key: str = "complete_story"
    name: str = "Complete Story"
    icon: str = "book-check"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False
    inputs: ClassVar[dict[str, InputKind]] = {"story": _STORY}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        account = resolve_account_or_none(actor)
        story, error = _story_or_error(kwargs.get("story_id"))
        if error:
            return error

        denial = _lead_gm_deny_result(account, story)
        if denial:
            return denial

        try:
            complete_story(story=story)
        except StoryError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, message=f"Story '{story.title}' completed.")


@dataclass
class StartStoryAction(Action):
    """Place a story that stands on no episode on its first one (#5764).

    The web reaches the same service through ``POST /api/episodes/{id}/start/``.
    """

    key: str = "start_story"
    name: str = "Start Story"
    icon: str = "play"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False
    inputs: ClassVar[dict[str, InputKind]] = {"episode": _EPISODE}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        episode, error = _episode_or_error(kwargs.get("episode_id"))
        if error:
            return error

        denial = _lead_gm_deny_result(resolve_account_or_none(actor), _story_for_object(episode))
        if denial:
            return denial

        try:
            start_story(episode)
        except StoryNotStartableError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, message=f"The story starts on '{episode.title}'.")


@dataclass
class ResolveEpisodeAction(Action):
    """Advance a story's active progress through its episode transition.

    Routing is automatic (#3565): the transition fires by authored order,
    so this never accepts a caller-chosen transition.
    """

    key: str = "resolve_episode"
    name: str = "Resolve Episode"
    icon: str = "arrow-right-circle"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False
    inputs: ClassVar[dict[str, InputKind]] = {
        "episode": _EPISODE,
        "notes": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        account = resolve_account_or_none(actor)
        episode, error = _episode_or_error(kwargs.get("episode_id"))
        if error:
            return error

        story = _story_for_object(episode)
        denial = _lead_gm_deny_result(account, story)
        if denial:
            return denial

        progress = get_active_progress_for_story(story)
        if progress is None:
            return ActionResult(success=False, message=_NO_PROGRESS)

        try:
            gm_profile = account.gm_profile
        except (GMProfile.DoesNotExist, AttributeError):
            gm_profile = None

        try:
            resolve_episode(
                progress=progress,
                gm_notes=_notes(kwargs),
                resolved_by=gm_profile,
            )
        except StoryError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(success=True, message=f"Episode '{episode.title}' resolved.")


@dataclass
class PromoteEpisodeAction(Action):
    """Change the maturity of an episode."""

    key: str = "promote_episode"
    name: str = "Promote Episode"
    icon: str = "trending-up"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False
    inputs: ClassVar[dict[str, InputKind]] = {
        "episode": _EPISODE,
        "maturity": Choice(StoryMaturity),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        account = resolve_account_or_none(actor)
        episode, error = _episode_or_error(kwargs.get("episode_id"))
        if error:
            return error

        story = _story_for_object(episode)
        denial = _lead_gm_deny_result(account, story)
        if denial:
            return denial

        target_maturity, error = _target_maturity_or_error(kwargs.get("maturity"))
        if error:
            return error

        try:
            promote_episode_maturity(episode, target=target_maturity)
        except StoryError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"Episode '{episode.title}' promoted to {target_maturity.label}.",
        )


def _declared_danger_or_error(
    account: AccountDB | None, raw: object
) -> tuple[str, ActionResult | None]:
    """The danger a GM writes down after a beat, or the refusal (#4599, rule 31).

    The same shared check the web uses (``gm.services.danger_problem``): a level the
    game does not know is named back with the levels it does, and a level above the
    GM's own cap is refused.
    """
    from world.gm.services import danger_problem  # noqa: PLC0415

    if raw is None or raw == "":
        return RenownRisk.NONE, None
    if raw not in RenownRisk.values:
        levels = ", ".join(RenownRisk.values)
        return RenownRisk.NONE, ActionResult(success=False, message=f"Danger is one of: {levels}.")
    problem = danger_problem(account, str(raw))
    if problem:
        return RenownRisk.NONE, ActionResult(success=False, message=problem)
    return RenownRisk(raw), None


@dataclass
class MarkBeatAction(Action):
    """Record a GM-marked outcome on a beat."""

    key: str = "mark_beat"
    name: str = "Mark Beat"
    icon: str = "flag"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False
    # A beat has no title, so it is typed by its number alone.
    inputs: ClassVar[dict[str, InputKind]] = {
        "beat": sent_as("beat_id", Number(minimum=1)),
        "outcome": Choice(BeatOutcome),
        "danger": Choice(RenownRisk, optional=True),
        "notes": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        account = resolve_account_or_none(actor)
        beat, error = _beat_or_error(kwargs.get("beat_id"))
        if error:
            return error

        if not _actor_may_mark_beat(account, beat):
            return _beat_refusal(account, beat, _NO_MARK_PERMISSION)

        outcome, error = _beat_outcome_or_error(kwargs.get("outcome"))
        if error:
            return error

        danger, error = _declared_danger_or_error(
            account, kwargs.get("danger_declared_after") or kwargs.get("danger")
        )
        if error:
            return error

        story = _story_for_object(beat)
        progress = get_active_progress_for_story(story)
        if progress is None:
            return ActionResult(success=False, message=_NO_PROGRESS)

        # Whoever is actually marking (Lead GM or an approved AGM — already
        # gated by _actor_may_mark_beat above) is the GM credited with GM
        # Story Reward XP (#2123), never silently the Lead GM.
        try:
            gm_profile = account.gm_profile
        except (GMProfile.DoesNotExist, AttributeError):
            gm_profile = None

        try:
            record_gm_marked_outcome(
                progress=progress,
                beat=beat,
                outcome=outcome,
                gm_notes=_notes(kwargs),
                resolved_by=gm_profile,
                danger_declared_after=danger,
            )
        except (StoryError, ValueError) as exc:
            return ActionResult(success=False, message=str(exc))

        return ActionResult(success=True, message=f"Beat marked {outcome.label}.")


def _stakes_declaration_text(beat: Beat, activation: StakeContractActivation) -> str:
    """Compose the room-visible stakes declaration (#1770 pillar 9).

    Lists each stake's severity label + player_summary and the effective
    risk the activation locked in. Branch contents are never included.
    """
    effective_label = RenownRisk(activation.effective_risk).label
    lines = [f"|wStakes are declared|n (effective risk: {effective_label}):"]
    lines.extend(
        f"  - {stake.get_severity_display()}: {stake.player_summary}" for stake in beat.stakes.all()
    )
    return "\n".join(lines)


def _actor_may_declare_stakes(account: AccountDB | None, beat: Beat, scene: Scene) -> bool:
    """Whether *account* may declare this beat's stakes into *scene* (#1770 PR4).

    Beat-mark permission (Lead GM / staff / approved AGM) OR the scene's GM.
    The scene-GM leg is deliberately broader than story roles — a freeform
    scene's GM may not hold any story-level role — and it is safe ONLY
    because the caller separately requires the beat's episode to be linked
    to the current scene via EpisodeScene: a scene GM can declare exactly
    the beats attached to their own scene, nothing else.
    """
    return _actor_may_mark_beat(account, beat) or scene.is_gm(account)


def _present_participant_sheets(scene: Scene) -> list[CharacterSheet]:
    """Sheets of scene participants whose characters are physically present.

    ``active_participant_personas()`` already keeps only the characters standing in the
    scene's room (#5288), so an account's off-scene alts never skew the activation's
    ``party_average_level``. A scene with no room has no one present here, unlike the
    handler, which keeps everyone for a battle scene. Deduped, order-preserving.
    """
    if scene.room is None:
        return []
    sheets = [
        persona.character_sheet for persona in scene.persona_handler.active_participant_personas()
    ]
    return list(dict.fromkeys(sheets))


@dataclass
class DeclareStakesAction(Action):
    """Present and lock a beat's stakes contract for the current scene (#1770 PR4).

    The opt-in moment for freeform (non-combat, non-mission) play: the GM
    declares the wager to the room, and the contract locks for the scene's
    present participants. Gated to whoever may mark the beat (Lead GM /
    staff / approved AGM) or the scene's GM — the latter bounded by the
    EpisodeScene linkage check (see _actor_may_declare_stakes).
    """

    key: str = "declare_stakes"
    name: str = "Declare Stakes"
    icon: str = "scale"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415
        from flows.service_functions.communication import message_location  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.societies.constants import RenownRisk  # noqa: PLC0415
        from world.stories.constants import BeatOutcome  # noqa: PLC0415
        from world.stories.models import EpisodeScene  # noqa: PLC0415
        from world.stories.services.boundaries import check_stake_boundaries  # noqa: PLC0415
        from world.stories.services.stakes import activate_stakes_contract  # noqa: PLC0415

        account = resolve_account_or_none(actor)
        beat, error = _beat_or_error(kwargs.get("beat_id"))
        if error:
            return error

        scene = get_active_scene(actor.location)
        if scene is None:
            return _beat_refusal(account, beat, "There is no active scene here.")

        if not _actor_may_declare_stakes(account, beat, scene):
            return _beat_refusal(account, beat, _NO_DECLARE_PERMISSION)

        # The scene-GM permission leg is bounded by this linkage: only beats
        # whose episode is attached to THIS scene can be declared here.
        if not EpisodeScene.objects.filter(episode=beat.episode, scene=scene).exists():
            return _beat_refusal(account, beat, "That beat's episode is not linked to this scene.")

        if beat.outcome != BeatOutcome.UNSATISFIED:
            return ActionResult(
                success=False,
                message="That beat is already resolved; its stakes can no longer be declared.",
            )

        if beat.risk == RenownRisk.NONE or not beat.stakes.exists():
            return ActionResult(
                success=False,
                message="That beat has no stakes to declare (risk NONE or no stakes authored).",
            )

        sheets = _present_participant_sheets(scene)
        if not sheets:
            return ActionResult(
                success=False,
                message="No active participants are present to commit to these stakes.",
            )

        report = check_stake_boundaries(beat.stakes.all(), sheets)
        if not report.cleared:
            # The private reason is never surfaced (ADR-0033).
            return ActionResult(success=False, message="These stakes could not be presented.")

        activation = activate_stakes_contract(beat, sheets)

        text = _stakes_declaration_text(beat, activation)
        sdm = context.scene_data if context else SceneDataManager()
        caller_state = sdm.initialize_state_for_object(actor)
        message_location(caller_state, text)

        return ActionResult(success=True, message=text)


# ---------------------------------------------------------------------------
# #2119 — Player→GM recruitment loop: GroupStoryRequest lifecycle actions.
#
# Web and telnet both dispatch through these Action subclasses (Decision 8) —
# NOT a bespoke DRF @action like StoryGMOffer.accept/decline/withdraw, which
# is precisely why StoryGMOffer has no telnet verb today.
# ---------------------------------------------------------------------------


def _acting_sheet_or_none(actor: ObjectDB) -> CharacterSheet | None:
    """The sheet of the character taking the action, or None (#5288).

    Covenant authority is the acting character's rank, never a rank another of the
    account's characters holds.
    """
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


@dataclass
class RequestGMForCovenantAction(Action):
    """Post an open, broadcast ask for a GM to run a story for a covenant."""

    key: str = "request_gm_for_covenant"
    name: str = "Request a GM"
    icon: str = "megaphone"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {
        "covenant": Record(OwnCovenant(), optional=True),
        "message": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import can_request_gm_for_covenant  # noqa: PLC0415
        from world.stories.services.tables import request_gm_for_covenant  # noqa: PLC0415

        account = resolve_account_or_none(actor)
        membership, error = acting_membership(actor, kwargs)
        if error:
            return error
        covenant = membership.covenant

        sheet = _acting_sheet_or_none(actor)
        allowed = account is not None and (
            account.is_staff
            or (sheet is not None and can_request_gm_for_covenant(covenant, character_sheet=sheet))
        )
        if not allowed:
            return ActionResult(success=False, message=_NO_REQUEST_GM_PERMISSION)

        try:
            request = request_gm_for_covenant(
                covenant=covenant,
                requested_by_account=account,
                message=kwargs.get("message", ""),
            )
        except GroupStoryRequestError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"Your covenant's request for a GM has been posted (#{request.pk}).",
        )


@dataclass
class ClaimGroupStoryRequestAction(Action):
    """A GM claims a covenant's open request, creating the GROUP-owned story."""

    key: str = "claim_group_story_request"
    name: str = "Claim Group Story Request"
    icon: str = "flag-triangle-right"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {"request": sent_as("request_id", Number(minimum=1))}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.models import GMTable  # noqa: PLC0415
        from world.stories.services.tables import claim_group_story_request  # noqa: PLC0415

        account = resolve_account_or_none(actor)
        try:
            gm_profile = account.gm_profile if account is not None else None
        except GMProfile.DoesNotExist:
            gm_profile = None
        if gm_profile is None:
            return ActionResult(success=False, message=_NO_CLAIM_PERMISSION)

        request, error = _group_story_request_or_error(kwargs.get("request_id"))
        if error:
            return error

        table = None
        table_id = kwargs.get("table_id")
        if table_id is not None:
            try:
                table = GMTable.objects.get(pk=table_id, gm=gm_profile)
            except (GMTable.DoesNotExist, ValueError):
                return ActionResult(success=False, message="No such table.")

        try:
            claimed = claim_group_story_request(
                request=request,
                gm_profile=gm_profile,
                table=table,
                title=kwargs.get("title", ""),
                description=kwargs.get("description", ""),
            )
        except GroupStoryRequestError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=(
                f"You claim {claimed.covenant.name}'s request; "
                f"'{claimed.created_story.title}' begins."
            ),
        )


@dataclass
class WithdrawGroupStoryRequestAction(Action):
    """Withdraw a covenant's pending open ask for a GM."""

    key: str = "withdraw_group_story_request"
    name: str = "Withdraw Group Story Request"
    icon: str = "x-circle"
    category: str = "story"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    # The web names the request by its number under ``request_id``; a typed line names the
    # covenant, whose open request is the one withdrawn.
    inputs: ClassVar[dict[str, InputKind]] = {"covenant": Record(OwnCovenant(), optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.covenants.services import can_request_gm_for_covenant  # noqa: PLC0415
        from world.stories.services.tables import withdraw_group_story_request  # noqa: PLC0415

        account = resolve_account_or_none(actor)
        request_id = kwargs.get("request_id")
        if request_id is None:
            membership, error = acting_membership(actor, kwargs)
            if error:
                return error
            pending = GroupStoryRequest.objects.filter(
                covenant=membership.covenant, status=GroupStoryRequestStatus.PENDING
            ).first()
            if pending is None:
                return ActionResult(success=False, message=_NO_OPEN_REQUEST)
            request_id = pending.pk
        request, error = _group_story_request_or_error(request_id)
        if error:
            return error

        is_author = account is not None and request.requested_by_account_id == account.id
        is_staff = account is not None and account.is_staff
        sheet = _acting_sheet_or_none(actor)
        has_authority = sheet is not None and can_request_gm_for_covenant(
            request.covenant, character_sheet=sheet
        )
        if not (is_author or is_staff or has_authority):
            return ActionResult(success=False, message=_NO_WITHDRAW_REQUEST_PERMISSION)

        try:
            withdrawn = withdraw_group_story_request(request=request)
        except GroupStoryRequestError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You withdraw {withdrawn.covenant.name}'s request for a GM.",
        )
