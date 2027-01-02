"""The actions behind the ``mission`` command (#1349, #5350).

``mission`` is the telnet face of the mission play services (``world.missions.services.play``,
``journal``, ``run``, ``report``, ``boards``, ``opportunities``); the web's
``MissionJournalViewSet`` calls the same services. Each sub-verb is an action whose
``perform()`` calls them for the acting character and returns the lines the player is told; a
``CommandError`` it raises is the refusal, in the words the command always used.

A mission, or an invite to one, is typed by the number the journal prints, and only the
character's own is found: the number of a mission someone else runs reads ``not found``, like
one that does not exist. A beat's options are chosen by the ordinal ``mission beat`` prints
(``option=2``), since the list already fans out one entry per challenge approach.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.definitions.command_lines import CommandLinesAction
from actions.definitions.invoke_inputs import invocation_choice, invoke_inputs
from actions.definitions.row_inputs import RowByNumber
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.inputs.kinds import Choice, InputKind, Number, Record, Target, Text
from actions.inputs.shapes import PersonSeen
from commands.exceptions import CommandError
from world.checks.text import card_text, check_line_text
from world.currency.constants import format_coppers
from world.missions.constants import ReportStyle
from world.missions.models import MissionInstance, MissionInvite

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.missions.services.journal import JournalEntry
    from world.missions.types import BeatOption, GroupBeatView

_ERR_CHOOSE_NUMBER = "Choose an option by its number, e.g. 'mission resolve <id> option=1'."
_INVOKE_HINT = (
    "To call on a being's favor before a check: 'mission resolve {pk} option=<n> "
    "invoke=<being> [line=<words>]'. 'invoke' lists the beings you can call on."
)


def _own_missions(actor: ObjectDB) -> QuerySet[MissionInstance]:  # noqa: OBJECTDB_PARAM - the acting character
    """The missions the character takes part in: no other mission is found, or counted."""
    return MissionInstance.objects.filter(participants__character_id=actor.pk)


def _own_invites(actor: ObjectDB) -> QuerySet[MissionInvite]:  # noqa: OBJECTDB_PARAM - the acting character
    """The invitations addressed to any face the character's sheet owns.

    Ownership spans every face: an invite sent to the primary is still answerable while the
    player presents as an alt.
    """
    return MissionInvite.objects.filter(target_persona__character_sheet=actor.sheet_data)


_MISSION = Record(RowByNumber(MissionInstance, _own_missions))
_INVITE = Record(RowByNumber(MissionInvite, _own_invites))


# The web beat cards say the same (``BeatCard``).
_WAITS_FOR_ACT = "This step ends when your character does what it asks."


def _option_line(ordinal: int, option: BeatOption) -> str:
    """One numbered option: the check's head and what can kill, as the other telnet lines
    carry a check ("[Climb · Hard (-1)] Climb the face. A Failure can kill."), else the label
    alone."""
    if option.check_card is not None:
        return f"  {ordinal}) {card_text(option.check_card, title=option.label)}"
    suffix = f" [{option.check_type_name}]" if option.check_type_name else ""
    return f"  {ordinal}) {option.label}{suffix}"


def _feeds_lines(option: BeatOption) -> list[str]:
    """What an option pays at once, one line per resonance (#5124, #5327), as the web shows it:
    "Pays you Mercy at once: this option is about sparing them." Never an amount."""
    return [
        f"     Pays you {feed.resonance_name} at once{f': {feed.reason}' if feed.reason else '.'}"
        for feed in option.feeds
    ]


def _option_at(options: tuple[BeatOption, ...], ordinal: int) -> BeatOption:
    if ordinal < 1 or ordinal > len(options):
        msg = (
            f"There is no option {ordinal} here (choose 1-{len(options)})."
            if options
            else "There are no options to choose at this beat."
        )
        raise CommandError(msg)
    return options[ordinal - 1]


def _require_group_beat(instance: MissionInstance) -> None:
    from world.missions.services.multiplayer import is_group_beat  # noqa: PLC0415

    if not is_group_beat(instance):
        msg = (
            f"Mission #{instance.pk} isn't a group decision. Use "
            f"'mission resolve {instance.pk} option=<n>'."
        )
        raise CommandError(msg)


def _beat_lines(instance: MissionInstance, beat: Any) -> list[str]:
    lines = [f"|w{beat.template_name} — {beat.node_key}|n"]
    if beat.flavor_text:
        lines.append(beat.flavor_text)
    if not beat.options:
        lines.append(
            f"({beat.act_asked or _WAITS_FOR_ACT})"
            if beat.waits_for_act
            else "(There are no options here. Follow where the compass points.)"
        )
    for i, opt in enumerate(beat.options, 1):
        lines.append(_option_line(i, opt))
        lines.extend(_feeds_lines(opt))
    if beat.options:
        lines.append(f"Use 'mission resolve {instance.pk} option=<n>' to choose.")
    if any(opt.rolls_check for opt in beat.options):
        lines.append(_INVOKE_HINT.format(pk=instance.pk))
    return lines


def _report_lines(instance_id: int, report_to: tuple[str, ...]) -> list[str]:
    """Who takes the report of a run that has ended and is not paid yet, and how to make it."""
    if not report_to:
        return []
    styles = "||".join(ReportStyle.values)  # a single bar opens a color code on telnet
    return [
        f"To be paid, report to {' or '.join(report_to)} "
        f"and type 'mission report {instance_id} style=<{styles}>'."
    ]


def _resolved_lines(instance: MissionInstance, resolved: Any) -> list[str]:
    from world.missions.services.journal import report_to_by_instance  # noqa: PLC0415

    lines = []
    invocation = resolved.invocation
    if invocation is not None:
        from world.missions.services.invocation import format_invocation_breakdown  # noqa: PLC0415

        lines.append(format_invocation_breakdown(invocation))
    if resolved.check_line is not None:
        lines.append(check_line_text(resolved.check_line, who="You"))
    lines.append(resolved.story_text)
    if resolved.outcome_name:
        lines.append(f"Outcome: {resolved.outcome_name}.")
    if resolved.is_terminal:
        if resolved.epilogue:
            lines.append(resolved.epilogue)
        lines.append("This mission is complete.")
        lines.extend(
            _report_lines(instance.pk, report_to_by_instance([instance]).get(instance.pk, ()))
        )
    else:
        lines.append(f"Use 'mission beat {instance.pk}' to see what comes next.")
    return lines


def _group_result_lines(instance: MissionInstance, result: Any) -> list[str]:
    from world.missions.services.multiplayer import PHASE_VOTE  # noqa: PLC0415

    if result.resolved is not None:
        return ["The group decides.", *_resolved_lines(instance, result.resolved)]
    view = result.group_beat
    if view is None:
        return [f"Mission #{instance.pk} group decision updated."]
    lines = [f"|wGroup decision — {view.node_key}|n (phase: {view.phase})"]
    if view.flavor_text:
        lines.append(view.flavor_text)
    if view.asks_reader and not view.options and view.waits_for_act:
        lines.append(f"({view.act_asked or _WAITS_FOR_ACT})")
    elif view.asks_reader:
        for i, opt in enumerate(view.options, 1):
            lines.append(_option_line(i, opt))
            lines.extend(_feeds_lines(opt))
        verb = "vote" if view.phase == PHASE_VOTE else "pick"  # noqa: STRING_LITERAL
        lines.append(f"Use 'mission {verb} {instance.pk} option=<n>'.")
    lines.extend(_support_lines(instance, view))
    return lines


def _support_lines(instance: MissionInstance, view: GroupBeatView) -> list[str]:
    """Who has helped at this beat, and the ways to help open to the reader, by the number
    ``mission support`` takes (#2046). A move they do not qualify for shows its rumor alone.
    The view holds no way to help for somebody who cannot help here any more."""
    lines = [
        f"Help given by {support.character_name}: {support.label}"
        for support in view.declared_supports
    ]
    moves = list(enumerate(view.support_moves, 1))
    ways = [
        f"  {i}) {move.label} (rolls {move.check_type_name}"
        f"{f', casts {move.casts}' if move.casts else ''})"
        for i, move in moves
        if not move.rumored
    ]
    if ways:
        lines += ["You can help instead:", *ways]
        lines.append(f"Use 'mission support {instance.pk} option=<n>' to help.")
    lines.extend(move.rumor_text for _, move in moves if move.rumored)
    return lines


@dataclass
class MissionCommandAction(CommandLinesAction):
    """The base of the mission sub-verb actions."""

    icon: str = "map"
    category: str = "missions"


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def _journal_entry_lines(entry: JournalEntry) -> list[str]:
    """One journal entry: a header line and, when it has them, a project line, a story line and
    the closing text of a mission that has ended."""
    node = f" — at {entry.current_node_key}" if entry.current_node_key else ""
    lines = [f"  [#{entry.instance_id}] {entry.template_name} ({entry.status}){node}"]
    if entry.target_project_name is not None:
        progress = entry.target_project_progress or 0
        threshold = entry.target_project_threshold or "?"
        lines.append(
            f"    Advances: {entry.target_project_name} "
            f"({progress}/{threshold}, +{entry.target_project_granted} this run)"
        )
    if entry.source_beat_story_title is not None:
        hint = f" — {entry.source_beat_hint}" if entry.source_beat_hint else ""
        lines.append(f"    Story: {entry.source_beat_story_title}{hint}")
    if entry.epilogue:
        lines.append(f"    {entry.epilogue}")
    lines.extend(f"    {line}" for line in _report_lines(entry.instance_id, entry.report_to))
    return lines


def _pending_invite_lines(actor: ObjectDB) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
    """The pending invites addressed to any face the character owns (#887): a private
    self-view, so an invite sent to the primary still shows while the player is an alt."""
    from world.scenes.block_services import closed_waiting_ids  # noqa: PLC0415

    pending = MissionInvite.objects.filter(
        target_persona__character_sheet=actor.sheet_data,
        response=MissionInvite.Response.PENDING,
    ).select_related("instance__template", "target_persona", "invited_by")
    hidden = closed_waiting_ids((row.pk, row.invited_by, row.target_persona) for row in pending)
    return [
        f"  [invite #{row.pk}] {row.instance.template.name} ({row.target_persona.name}) "
        f"— 'mission accept {row.pk}' / 'mission decline {row.pk}'"
        for row in pending
        if row.pk not in hidden
    ]


def _pending_summons_lines(actor: ObjectDB) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
    """The pending summonses directed at any face the character owns (#2050)."""
    from world.npc_services.constants import SummonsStatus  # noqa: PLC0415
    from world.npc_services.models import OfferSummons  # noqa: PLC0415

    pending = (
        OfferSummons.objects.filter(
            target_persona__character_sheet=actor.sheet_data, status=SummonsStatus.PENDING
        )
        .select_related("offer__role")
        .order_by("created_at")
    )
    lines = []
    for row in pending:
        deadline = f" (expires {row.expires_at:%Y-%m-%d %H:%M})" if row.expires_at else ""
        lines.append(
            f"  [summons #{row.pk}] {row.offer.role.name}: {row.message}{deadline}\n"
            f"    — 'hire accept {row.pk}' / 'hire decline {row.pk}'"
        )
    return lines


@dataclass
class MissionJournalAction(MissionCommandAction):
    """List the character's mission journal, with the invites and summonses waiting on them."""

    key: str = "mission_journal"
    name: str = "Mission Journal"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.journal import journal_for  # noqa: PLC0415

        entries = journal_for(actor)
        lines = ["|wYour missions:|n"]
        if not entries:
            lines.append("  (none)")
        for entry in entries:
            lines.extend(_journal_entry_lines(entry))
        lines.extend(_pending_invite_lines(actor))
        lines.extend(_pending_summons_lines(actor))
        return lines


@dataclass
class MissionBeatAction(MissionCommandAction):
    """Show a mission's current beat and its numbered options."""

    key: str = "mission_beat"
    name: str = "Mission Beat"
    inputs: ClassVar[dict[str, InputKind]] = {"mission": _MISSION}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.multiplayer import is_group_beat  # noqa: PLC0415
        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            beat_for,
            group_beat,
        )

        instance = kwargs["mission"]
        concluded = [f"Mission #{instance.pk} has concluded."]
        if instance.closing_text:
            concluded.append(instance.closing_text)
        if instance.current_node is None:
            return concluded
        try:
            if is_group_beat(instance):
                return _group_result_lines(instance, group_beat(instance, actor))
            beat = beat_for(instance, actor)
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return concluded if beat is None else _beat_lines(instance, beat)


# ---------------------------------------------------------------------------
# Single-player
# ---------------------------------------------------------------------------


@dataclass
class MissionResolveAction(MissionCommandAction):
    """Choose option ``option`` at the current beat of a single-player mission, calling on a
    being's favor first if the line names one."""

    key: str = "mission_resolve"
    name: str = "Resolve A Mission Beat"
    inputs: ClassVar[dict[str, InputKind]] = {
        "mission": _MISSION,
        "option": Number(minimum=1),
        **invoke_inputs(),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            beat_for,
            refuse_group_beat,
            resolve_beat_option,
        )

        instance = kwargs["mission"]
        invoke = invocation_choice(kwargs)
        try:
            refuse_group_beat(instance)
            beat = beat_for(instance, actor)
            if beat is None:
                msg = f"Mission #{instance.pk} has concluded."
                raise CommandError(msg)
            option = _option_at(beat.options, kwargs["option"])
            resolved = resolve_beat_option(
                instance,
                actor,
                option_id=option.option_id,
                approach_id=option.approach_id,
                invoke=invoke,
            )
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return _resolved_lines(instance, resolved)


@dataclass
class MissionAbandonAction(MissionCommandAction):
    """Abandon an active run: the contract holder's."""

    key: str = "mission_abandon"
    name: str = "Abandon A Mission"
    inputs: ClassVar[dict[str, InputKind]] = {"mission": _MISSION}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.play import BeatActionError, abandon_mission  # noqa: PLC0415

        try:
            result = abandon_mission(kwargs["mission"], actor)
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"You abandon {result.template.name} (#{result.pk}). Status: {result.status}."]


@dataclass
class MissionReportAction(MissionCommandAction):
    """Report a resolved run's outcome to the giver, humbly, accurately or embellished (#1753)."""

    key: str = "mission_report"
    name: str = "Report A Mission"
    inputs: ClassVar[dict[str, InputKind]] = {
        "mission": _MISSION,
        "style": Choice(ReportStyle),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.report import (  # noqa: PLC0415
            MissionReportError,
            report_mission,
        )

        try:
            result = report_mission(
                instance=kwargs["mission"], style=str(kwargs["style"]), reporter=actor
            )
        except MissionReportError as exc:
            raise CommandError(exc.user_message) from exc
        line = (
            f"You report {result.instance.template.name} (#{result.instance.pk}) — {result.style}."
        )
        if result.embellish_success is False:
            line += " Your embellishment falls flat."
        if result.money:
            line += f" You are paid {format_coppers(result.money)}."
        return [line]


@dataclass
class MissionTaleAction(MissionCommandAction):
    """Write your epilogue for a completed run (#2047)."""

    key: str = "mission_tale"
    name: str = "Tell A Mission Tale"
    inputs: ClassVar[dict[str, InputKind]] = {"mission": _MISSION, "tale": Text()}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.play import BeatActionError, save_run_tale  # noqa: PLC0415

        instance = kwargs["mission"]
        try:
            save_run_tale(instance, actor, str(kwargs["tale"]).strip())
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"You tell your tale of {instance.template.name} (#{instance.pk})."]


# ---------------------------------------------------------------------------
# Invite and respond (#887)
# ---------------------------------------------------------------------------


@dataclass
class MissionInviteAction(MissionCommandAction):
    """Invite a character here to a mission you run: face to face, as the face you wear."""

    key: str = "mission_invite"
    name: str = "Invite To A Mission"
    # The invitee is the face the name typed names (#5403); the web sends it as
    # ``target_persona_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "mission": _MISSION,
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.run import InviteError, invite_to_mission  # noqa: PLC0415
        from world.scenes.name_search import worn_persona  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        instance = kwargs["mission"]
        person = kwargs["target"]
        if person.character.character_sheet is None:
            msg = f"{person.character.get_display_name(actor)} is not a character."
            raise CommandError(msg)
        # Invites are face-to-face: the holder acts as the face they currently present (#981).
        holder_persona = active_persona_for_sheet(actor.sheet_data)
        try:
            invite = invite_to_mission(instance, holder_persona, person.persona)
        except InviteError as exc:
            raise CommandError(exc.user_message) from exc
        invitee_name = (
            person.character.get_display_name(actor)
            if person.persona == worn_persona(person.character)
            else person.persona.name
        )
        return [f"You invite {invitee_name} to join mission #{instance.pk} (invite #{invite.pk})."]


def _respond(kwargs: dict[str, Any], *, accept: bool) -> list[str]:
    from world.missions.services.run import InviteError, respond_to_mission_invite  # noqa: PLC0415

    invite = kwargs["invite"]
    decision = MissionInvite.Response.ACCEPTED if accept else MissionInvite.Response.DECLINED
    try:
        respond_to_mission_invite(invite, decision)
    except InviteError as exc:
        raise CommandError(exc.user_message) from exc
    verb = "accept" if accept else "decline"
    return [f"You {verb} the invitation to mission #{invite.instance_id}."]


@dataclass
class MissionAcceptAction(MissionCommandAction):
    """Accept an invitation to a mission."""

    key: str = "mission_accept"
    name: str = "Accept A Mission Invite"
    inputs: ClassVar[dict[str, InputKind]] = {"invite": _INVITE}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _respond(kwargs, accept=True)


@dataclass
class MissionDeclineAction(MissionCommandAction):
    """Decline an invitation to a mission."""

    key: str = "mission_decline"
    name: str = "Decline A Mission Invite"
    inputs: ClassVar[dict[str, InputKind]] = {"invite": _INVITE}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _respond(kwargs, accept=False)


# ---------------------------------------------------------------------------
# Group decision
# ---------------------------------------------------------------------------


@dataclass
class MissionPickAction(MissionCommandAction):
    """Group decision, stage one: submit your pick, calling on a being's favor first if the
    line names one."""

    key: str = "mission_pick"
    name: str = "Pick A Group Option"
    inputs: ClassVar[dict[str, InputKind]] = {
        "mission": _MISSION,
        "option": Number(minimum=1),
        **invoke_inputs(),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            group_beat,
            submit_group_pick,
        )

        instance = kwargs["mission"]
        _require_group_beat(instance)
        invoke = invocation_choice(kwargs)
        try:
            before = group_beat(instance, actor)
            if before.resolved is not None:
                return _group_result_lines(instance, before)
            option = _option_at(before.group_beat.options, kwargs["option"])
            result = submit_group_pick(
                instance,
                actor,
                option_id=option.option_id,
                approach_id=option.approach_id,
                invoke=invoke,
            )
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"You pick '{option.label}'.", *_group_result_lines(instance, result)]


@dataclass
class MissionVoteAction(MissionCommandAction):
    """Group decision, stage two: cast your vote."""

    key: str = "mission_vote"
    name: str = "Vote On A Group Option"
    inputs: ClassVar[dict[str, InputKind]] = {"mission": _MISSION, "option": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            cast_group_vote,
            group_beat,
        )

        instance = kwargs["mission"]
        _require_group_beat(instance)
        try:
            before = group_beat(instance, actor)
            if before.resolved is not None:
                return _group_result_lines(instance, before)
            option = _option_at(before.group_beat.options, kwargs["option"])
            result = cast_group_vote(instance, actor, option_id=option.option_id)
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"You vote for '{option.label}'.", *_group_result_lines(instance, result)]


@dataclass
class MissionSupportAction(MissionCommandAction):
    """Declare a support move in place of a pick or a vote (#2046)."""

    key: str = "mission_support"
    name: str = "Declare A Mission Support Move"
    inputs: ClassVar[dict[str, InputKind]] = {"mission": _MISSION, "option": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.play import (  # noqa: PLC0415
            BeatActionError,
            declare_support_play,
            group_beat,
        )
        from world.missions.services.support import support_moves_for  # noqa: PLC0415

        instance = kwargs["mission"]
        _require_group_beat(instance)
        before = group_beat(instance, actor)
        if before.resolved is not None:
            return _group_result_lines(instance, before)
        moves = support_moves_for(instance, instance.current_node, actor)
        ordinal = kwargs["option"]
        if ordinal > len(moves):
            raise CommandError(_ERR_CHOOSE_NUMBER)
        move = moves[ordinal - 1]
        try:
            result = declare_support_play(
                instance, actor, source_kind=move.source_kind, source_id=move.source_id
            )
        except BeatActionError as exc:
            raise CommandError(exc.user_message) from exc
        return [
            f"You declare support: {move.label}.",
            *_group_result_lines(instance, result),
        ]


# ---------------------------------------------------------------------------
# Discovery (#2044)
# ---------------------------------------------------------------------------


@dataclass
class MissionTakeAction(MissionCommandAction):
    """Accept a posting of the notice board here, by the number the board lists it under."""

    key: str = "mission_take"
    name: str = "Take A Mission Posting"
    inputs: ClassVar[dict[str, InputKind]] = {"posting": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.constants import GiverKind  # noqa: PLC0415
        from world.missions.models import MissionGiver  # noqa: PLC0415
        from world.missions.services.boards import (  # noqa: PLC0415
            BoardTakeError,
            postings_for_giver,
            take_from_board,
            waits_for_board,
        )

        room = actor.location
        if room is None:
            raise CommandError(NOT_IN_ROOM_MESSAGE)
        giver = (
            MissionGiver.objects.filter(
                target__db_location=room, giver_kind=GiverKind.BOARD, is_active=True
            )
            .prefetch_related("templates")  # noqa: PREFETCH_STRING
            .first()
        )
        if giver is None:
            return ["There is no notice board here."]
        available_at = waits_for_board(giver, actor)
        if available_at is not None:
            return [BoardTakeError.waiting(available_at).user_message]
        postings = postings_for_giver(giver, actor)
        if not postings:
            return ["There are no postings you're eligible for on this board."]
        ordinal = kwargs["posting"]
        if ordinal > len(postings):
            return [f"Choose a posting by its number (1-{len(postings)})."]
        try:
            instance = take_from_board(giver, actor, postings[ordinal - 1].template_id)
        except BoardTakeError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"You accept the posting: {instance.template.name}."]


@dataclass
class MissionOpportunitiesAction(MissionCommandAction):
    """List the missions on offer here, nearby and through the character's organizations."""

    key: str = "mission_opportunities"
    name: str = "Mission Opportunities"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.missions.services.opportunities import (  # noqa: PLC0415
            opportunities_for_character,
        )

        result = opportunities_for_character(actor)
        lines = ["|wOpportunities|n", ""]
        for heading, rows in (
            ("Here", result.here),
            ("Nearby", result.nearby),
            ("Your organizations", result.your_organizations),
        ):
            if rows:
                lines.append(f"|w{heading}:|n")
                lines.extend(f"  {row.name} - {row.pointer}" for row in rows)
        if not (result.here or result.nearby or result.your_organizations):
            lines.append("  There is nothing for you to follow up right now.")
        return lines
