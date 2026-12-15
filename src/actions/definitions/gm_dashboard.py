"""The GM dashboard and the GM narration-prompt queue, as actions (#2004, #4101, #5350).

``gm`` reads each of these through a form; the logic moved here out of the command, which is
now a thin reader. Every one reads the account the actor plays under, never a supplied one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Number, sent_as
from actions.kwarg_parsing import acting_account
from actions.prerequisites import Prerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.gm.models import GMPrompt

_NO_PROFILE = "You must have a GM profile to use this command."
_NO_PROMPT = "There is no such GM prompt."
_NO_PROMPTS_WAITING = "No GM prompts are waiting."


@dataclass
class _GMQueueAction(Action):
    """What the dashboard and the prompt queue share: no gate of their own, a GM's own rows."""

    category: str = "gm"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def get_prerequisites(self) -> list[Prerequisite]:
        return []


@dataclass
class GMDashboardAction(_GMQueueAction):
    """Show the GM dashboard: tables, sessions, stories needing attention (#2004)."""

    key: str = "gm_dashboard"
    name: str = "GM Dashboard"
    icon: str = "layout-dashboard"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.constants import GMPromptStatus, GMTableStatus  # noqa: PLC0415
        from world.gm.models import GMProfile, GMPrompt, GMTable  # noqa: PLC0415
        from world.gm.services import gm_evidence_summary  # noqa: PLC0415
        from world.stories.constants import StoryGMOfferStatus  # noqa: PLC0415
        from world.stories.models import StoryGMOffer  # noqa: PLC0415
        from world.stories.views import _collect_gm_queue  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        try:
            gm_profile = account.gm_profile
        except (GMProfile.DoesNotExist, AttributeError):
            return ActionResult(success=False, message=_NO_PROFILE)

        buckets = _collect_gm_queue(gm_profile)
        lines = ["GM Dashboard:"]
        lines.append(f"  Episodes ready to run: {len(buckets.episodes_ready)}")
        lines.append(f"  Pending AGM claims: {len(buckets.pending_claims)}")
        lines.append(f"  Assigned sessions: {len(buckets.assigned_requests)}")
        lines.append(f"  Stories waiting on you: {len(buckets.waiting_for_gm)}")

        my_tables = GMTable.objects.filter(gm=gm_profile, status=GMTableStatus.ACTIVE)
        lines.append(f"  Active tables: {my_tables.count()}")
        lines.extend(f"    [{table.pk}] {table.name}" for table in my_tables)

        pending_offers = StoryGMOffer.objects.filter(
            offered_to=gm_profile, status=StoryGMOfferStatus.PENDING
        ).count()
        lines.append(f"  Pending story offers: {pending_offers}")

        # R6-2: the waiting count includes NARRATED prompts, not just PENDING -- a
        # narrated-but-still-open prompt is still waiting on the GM to close it.
        waiting_prompts = GMPrompt.objects.filter(
            addressed_to=account,
            status__in=(GMPromptStatus.PENDING, GMPromptStatus.NARRATED),
        ).count()
        lines.append(f"  Narration prompts waiting: {waiting_prompts}")

        lines.append(f"  Open group requests: {len(buckets.open_group_requests)}")
        lines.extend(
            f"    [{req['request_id']}] {req['covenant_name']}"
            for req in buckets.open_group_requests
        )

        evidence = gm_evidence_summary(gm_profile)
        lines.append(f"  Level: {evidence.level} | Stories running: {evidence.stories_running}")
        return ActionResult(success=True, message="\n".join(lines))


def _prompt_subject(prompt: Any, names: dict[int, str]) -> str:
    """Who or what a prompt row is about: its subject, the stake, or the standoff group."""
    if names[prompt.pk]:
        return names[prompt.pk]
    if prompt.stake_outcome_id:
        return prompt.stake_outcome.stake.player_summary
    if prompt.standoff_group_id is not None:
        return prompt.standoff_group.name
    return ""


@dataclass
class ListGMPromptsAction(_GMQueueAction):
    """``gm prompts``: PENDING and NARRATED prompts visible to the caller in whatever scene is
    active where they stand (#4101).

    Controller amendment R6-2: a NARRATED prompt stays listed, marked as such, until the GM
    closes it with ``send``/``dismiss``/``done``. Ruling R12-2: one visibility source,
    ``visible_prompts_for_location``, which defers entirely to ``visible_prompts_for``, the same
    function the REST queue (``GET /api/gm/prompts/?scene=``) uses.
    """

    key: str = "list_gm_prompts"
    name: str = "GM Prompts"
    icon: str = "list"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.constants import GMPromptStatus  # noqa: PLC0415
        from world.gm.prompt_services import (  # noqa: PLC0415
            prompt_subject_names,
            prompt_telnet_commands,
            visible_prompts_for_location,
        )

        account = acting_account(actor, kwargs)
        prompts = list(visible_prompts_for_location(account, actor.location))
        if not prompts:
            return ActionResult(success=True, message=_NO_PROMPTS_WAITING)
        names = prompt_subject_names(prompts, account, viewer_sheet=actor.character_sheet)
        lines: list[str] = []
        for p in prompts:
            subject = _prompt_subject(p, names)
            status_tag = " (narrated)" if p.status == GMPromptStatus.NARRATED else ""
            lines.append(f"[{p.pk}] {p.get_kind_display()}{status_tag}: {subject}")
            if p.standoff_group_id is not None:
                from world.standoffs.services.proposals import (  # noqa: PLC0415
                    proposal_summary,
                )

                lines.append(f"  {proposal_summary(p.standoff_group)}")
            if p.pledge_id is not None or p.rite_performance_id is not None:
                from world.worship.steward_services import prompt_summary  # noqa: PLC0415

                lines.append(f"  {prompt_summary(p)}")
            if p.private_text:
                lines.append(f"  private: {p.private_text}")
            if p.room_text:
                lines.append(f"  room: {p.room_text}")
            if p.context_text:
                lines.append(f"  what happened: {p.context_text}")
            lines.append(f"  {prompt_telnet_commands(p)}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class SendGMPromptDefaultsAction(_GMQueueAction):
    """``gm prompt send <id>``: rulings R12-1 and R12-3 (#4101).

    Narrates whichever of a prompt's two authored defaults isn't already covered (skipping a
    blank one too), through the linked emit/pemit, then closes the prompt itself via the
    dismiss action. Every line it sends is covered by the time the close runs, so closing
    releases nothing extra and the GM never needs a separate ``done`` for a prompt sent through
    this verb.

    R12-3: coverage is read from ``prompt_narration_coverage`` -- the same computation
    ``_resolve_narration_prompt`` uses to decide what a close releases, never re-derived -- so
    re-running ``send`` after a partial failure narrates only the leg still missing.

    The private leg additionally checks the subject is physically present
    (``present_characters_in_room``, the same presence check ``NarrateGMPromptSerializer``
    uses for the REST chosen-receiver audience): an absent subject skips the private line and
    tells the GM; the room line still goes out regardless.
    """

    key: str = "send_gm_prompt_defaults"
    name: str = "Send GM Prompt Defaults"
    icon: str = "send"

    inputs: ClassVar[dict[str, InputKind]] = {"prompt": sent_as("prompt_id", Number(minimum=1))}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.definitions.dramatic_moments import DismissGMPromptAction  # noqa: PLC0415
        from world.gm.models import GMPrompt  # noqa: PLC0415
        from world.gm.prompt_services import (  # noqa: PLC0415
            prompt_narration_coverage,
            prompt_visible_to,
        )

        prompt = (
            GMPrompt.objects.filter(pk=kwargs.get("prompt_id"))
            .select_related("character_sheet__character", "scene")
            .first()
        )
        if prompt is None or not prompt_visible_to(acting_account(actor, kwargs), prompt):
            # One neutral reply for both "doesn't exist" and "exists but isn't yours": the same
            # IDOR-safe shape the REST object lookup already uses.
            return ActionResult(success=False, message=_NO_PROMPT)
        lines: list[str] = []
        room_covered, private_covered = prompt_narration_coverage(prompt)
        if not private_covered and prompt.private_text.strip() and prompt.character_sheet_id:
            failed = self._send_private(actor, prompt, lines)
            if failed is not None:
                return failed
        if not room_covered and prompt.room_text.strip():
            failed = self._send_room(actor, prompt)
            if failed is not None:
                return failed
        closed = DismissGMPromptAction().run(actor=actor, prompt_id=prompt.pk)
        lines.append("Sent and closed." if closed.success else closed.message)
        return ActionResult(success=closed.success, message="\n".join(lines))

    @staticmethod
    def _send_private(actor: ObjectDB, prompt: GMPrompt, lines: list[str]) -> ActionResult | None:
        """Send the prompt's private line when its subject is present."""
        from actions.definitions.communication import PemitAction  # noqa: PLC0415
        from world.gm.prompt_services import (  # noqa: PLC0415
            narration_location_for,
            present_characters_in_room,
            prompt_subject_name,
        )

        location = narration_location_for(prompt, actor)
        present = present_characters_in_room([prompt.character_sheet_id], location)
        subject_character = present.get(prompt.character_sheet_id)
        if subject_character is None:
            subject = prompt_subject_name(prompt) or "The subject"
            lines.append(
                f"{subject} isn't here; their private line goes out on its own"
                " when the prompt closes."
            )
            return None
        result = PemitAction().run(
            actor=actor,
            text=prompt.private_text,
            receivers=[subject_character],
            prompt=prompt.pk,
        )
        return None if result.success else _failed(result)

    @staticmethod
    def _send_room(actor: ObjectDB, prompt: GMPrompt) -> ActionResult | None:
        """Send the prompt's authored room line."""
        from actions.definitions.communication import EmitAction  # noqa: PLC0415

        result = EmitAction().run(actor=actor, text=prompt.room_text, prompt=prompt.pk)
        return None if result.success else _failed(result)


def _failed(result: ActionResult) -> ActionResult:
    return ActionResult(success=False, message=result.message or "Action failed")
