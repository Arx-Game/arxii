"""The actions behind the ``story`` command's player and custody sub-verbs (#5350).

``story`` used to call story services from the command itself and check who may in the
command. Each sub-verb is now an action whose ``run()`` holds that check and the service call,
so the command only declares where each input sits in the typed line (``commands/story.py``).
Each authorization mirrors the permission class the matching REST route uses, so telnet reaches
exactly what the web reaches.

``perform()`` of each action returns the lines the player is told; a ``CommandError`` it raises
is the refusal, kept in the words the command always used.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from django.contrib.auth.models import AnonymousUser

from actions.definitions.beat_routing import NO_SUCH_BEAT
from actions.definitions.command_lines import CommandLinesAction
from actions.inputs.kinds import Choice, Flag, InputKind, Number, Text
from commands.exceptions import CommandError
from commands.utils.gm_resolution import resolve_numeric_beat_id_or_error, resolve_story_or_error
from world.societies.constants import ImpactTier
from world.stories.constants import CustodyScope

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData
    from world.character_sheets.models import CharacterSheet
    from world.gm.models import GMProfile
    from world.stories.models import (
        Beat,
        CrossoverInvite,
        CustodyClearance,
        Story,
        StoryProtectedSubject,
    )

_NOT_OWNER_OR_LEAD = "You do not own or lead this story."
_NEEDS_GM_PROFILE = "You must have a GM profile to do that."


class SubjectKindWord(StrEnum):
    """The kind of subject a protection or a clearance request names, as a person types it.

    ``org`` and ``society`` say which one a faction is when a name matches both.
    """

    NPC_FATE = "npc_fate"
    PERSONAL_JEOPARDY = "personal_jeopardy"
    ITEM = "item"
    FACTION = "faction"
    ORG = "org"
    SOCIETY = "society"
    LOCATION = "location"
    CUSTOM = "custom"


def _account(actor: ObjectDB | None) -> AccountDB | None:  # noqa: OBJECTDB_PARAM - the acting character
    """The account behind the acting character, or None for a character nobody plays."""
    return actor.account if actor is not None else None


def _value(chosen: Any) -> str:
    """The text of a bound choice."""
    return str(chosen)


def _withdraw_treasured_signoff(
    beat: Beat, player_data: PlayerData, token: str, *, hidden: bool
) -> list[str]:
    """Withdraw an active sign-off visible to this player."""
    from world.stories.models import TreasuredSignoff  # noqa: PLC0415
    from world.stories.services.boundaries import withdraw_treasured_signoff  # noqa: PLC0415

    active = TreasuredSignoff.objects.filter(
        beat=beat, player_data=player_data, withdrawn_at__isnull=True
    ).select_related("treasured_subject")
    signoff = _match_subject_token(token, [(s.treasured_subject, s) for s in active])
    if signoff is None:
        if hidden:
            raise CommandError(NO_SUCH_BEAT)
        msg = f"No active sign-off for '{token}' on beat {beat.pk}."
        raise CommandError(msg)
    withdraw_treasured_signoff(signoff)
    return [f"Withdrawn: {signoff.treasured_subject.subject_label} on beat {beat.pk}."]


def _require_owner_or_lead(account: AccountDB | None, story: Story) -> None:
    """Mirror ``IsProtectedSubjectStoryOwnerOrStaff``/``user_owns_or_leads_story``."""
    from world.stories.permissions import user_owns_or_leads_story  # noqa: PLC0415

    if not (account and account.is_staff) and not user_owns_or_leads_story(account, story):
        raise CommandError(_NOT_OWNER_OR_LEAD)


def _require_gm_profile(account: AccountDB | None) -> GMProfile:
    """The account's GM profile. Deliberately no staff bypass, as ``IsGMProfile``."""
    from world.gm.models import GMProfile  # noqa: PLC0415

    if account is None:
        raise CommandError(_NEEDS_GM_PROFILE)
    try:
        return account.gm_profile
    except GMProfile.DoesNotExist as exc:
        raise CommandError(_NEEDS_GM_PROFILE) from exc


@dataclass
class StoryCommandAction(CommandLinesAction):
    """The base of the story sub-verb actions."""

    icon: str = "book-open"
    category: str = "story"


# ---------------------------------------------------------------------------
# The player's own stories (#1853)
# ---------------------------------------------------------------------------


def _my_active_entries(actor: ObjectDB) -> list[dict[str, Any]]:  # noqa: OBJECTDB_PARAM - the acting character
    from world.stories.services.dashboards import active_stories_for_sheet_ids  # noqa: PLC0415

    result = active_stories_for_sheet_ids([actor.pk])
    return [*result["character_stories"], *result["group_stories"], *result["global_stories"]]


@dataclass
class StoryListAction(StoryCommandAction):
    """List the caller's active stories across all three scopes."""

    key: str = "story_list"
    name: str = "List My Stories"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        entries = _my_active_entries(actor)
        if not entries:
            return ["You have no active stories."]
        lines = ["Your active stories:"]
        for entry in entries:
            episode_bit = (
                f' — currently in "{entry["current_episode_title"]}"'
                if entry["current_episode_title"]
                else ""
            )
            lines.append(
                f"  [{entry['story_id']}] {entry['story_title']}{episode_bit} "
                f"({entry['status_label']})"
            )
        return lines


_HIDDEN_BEAT_TITLE = "(Hidden Beat)"
_DEFAULT_BEAT_TITLE = "Beat"


def _beat_title(beat: Any) -> str:
    """The player hint, "(Hidden Beat)" for a secret beat, else "Beat"."""
    from world.stories.constants import BeatVisibility  # noqa: PLC0415

    if beat.player_hint and beat.player_hint.strip():
        return beat.player_hint
    if beat.visibility == BeatVisibility.SECRET:
        return _HIDDEN_BEAT_TITLE
    return _DEFAULT_BEAT_TITLE


@dataclass
class StoryBeatsAction(StoryCommandAction):
    """List the beats of one of the caller's active episodes, flagging pending sign-offs."""

    key: str = "story_beats"
    name: str = "List Story Beats"
    inputs: ClassVar[dict[str, InputKind]] = {"episode": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.boundaries.models import TreasuredSubject  # noqa: PLC0415
        from world.stories.models import Beat  # noqa: PLC0415
        from world.stories.permissions import beats_seen_by  # noqa: PLC0415
        from world.stories.services.boundaries import (  # noqa: PLC0415
            player_pending_treasured_signoffs,
        )

        episode_id = kwargs["episode"]
        my_episode_ids = {
            entry["current_episode_id"]
            for entry in _my_active_entries(actor)
            if entry["current_episode_id"] is not None
        }
        if episode_id not in my_episode_ids:
            msg = "That's not one of your active stories."
            raise CommandError(msg)
        account = _account(actor)
        in_episode = Beat.objects.filter(episode_id=episode_id)
        seen = set(
            beats_seen_by(account or AnonymousUser(), in_episode).values_list("pk", flat=True)
        )
        beats = list(in_episode.order_by("order"))
        player_data = account.player_data if account else None
        pending_by_beat: dict[int, tuple[int, ...]] = {}
        if player_data is not None:
            for entry in player_pending_treasured_signoffs(player_data, beats):
                pending_by_beat[entry.beat_id] = entry.treasured_subject_ids
        # A Secret beat is listed only while it waits for the player's own subject (#1853), and
        # tells them nothing else about itself.
        beats = [beat for beat in beats if beat.pk in seen or beat.pk in pending_by_beat]
        if not beats:
            return ["No beats yet for that episode."]
        pending_subject_ids = {tid for ids in pending_by_beat.values() for tid in ids}
        label_by_id = dict(
            TreasuredSubject.objects.filter(pk__in=pending_subject_ids).values_list(
                "pk", "subject_label"
            )
        )
        lines = ["Beats:"]
        for beat in beats:
            line = f"  [{beat.pk}] {_HIDDEN_BEAT_TITLE}"
            if beat.pk in seen:
                line = f"  [{beat.pk}] {_beat_title(beat)} ({beat.outcome or 'unsatisfied'})"
            for tid in pending_by_beat.get(beat.pk, ()):
                line += f"\n      SIGN-OFF NEEDED: {label_by_id.get(tid, '(unknown)')}"
            lines.append(line)
        return lines


def _match_subject_token[T](token: str, pairs: list[tuple[Any, T]]) -> T | None:
    """The result whose subject is named by *token* (a number or a label in any case)."""
    if token.isdigit():
        return next((result for subject, result in pairs if subject.pk == int(token)), None)
    return next(
        (result for subject, result in pairs if subject.subject_label.lower() == token.lower()),
        None,
    )


@dataclass
class StorySignoffAction(StoryCommandAction):
    """Grant, or withdraw, a player's sign-off on a treasured subject at a beat."""

    key: str = "story_signoff"
    name: str = "Sign Off A Beat"
    inputs: ClassVar[dict[str, InputKind]] = {
        "beat": Number(minimum=1),
        "subject": Text(),
        "withdraw": Flag(),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.boundaries.models import TreasuredSubject  # noqa: PLC0415
        from world.stories.models import Beat  # noqa: PLC0415
        from world.stories.permissions import beat_is_hidden_from  # noqa: PLC0415
        from world.stories.services.boundaries import (  # noqa: PLC0415
            grant_treasured_signoff,
            player_pending_treasured_signoffs,
        )

        beat = Beat.objects.filter(pk=resolve_numeric_beat_id_or_error(str(kwargs["beat"]))).first()
        account = _account(actor)
        # A Secret beat is there for a player only through their own subject: one that waits
        # for their sign-off, or one they signed off and take back.
        hidden = beat is not None and beat_is_hidden_from(account, beat)
        player_data = account.player_data if account else None
        if beat is None or (hidden and player_data is None):
            raise CommandError(NO_SUCH_BEAT)
        token = str(kwargs["subject"]).strip()
        if player_data is None:
            msg = "You have no player identity to sign off with."
            raise CommandError(msg)

        if kwargs.get("withdraw"):
            return _withdraw_treasured_signoff(beat, player_data, token, hidden=hidden)

        entries = player_pending_treasured_signoffs(player_data, [beat])
        if hidden and not entries:
            raise CommandError(NO_SUCH_BEAT)
        pending_ids: tuple[int, ...] = entries[0].treasured_subject_ids if entries else ()
        candidates = list(TreasuredSubject.objects.filter(pk__in=pending_ids))
        subject = _match_subject_token(token, [(s, s) for s in candidates])
        if subject is None:
            msg = f"No pending sign-off for '{token}' on beat {beat.pk}."
            raise CommandError(msg)
        grant_treasured_signoff(beat, player_data, subject)
        return [f"Signed off: {subject.subject_label} on beat {beat.pk}."]


# ---------------------------------------------------------------------------
# Custody protection (#2001)
# ---------------------------------------------------------------------------


def _resolve_character_sheet(actor: ObjectDB, name: str) -> CharacterSheet:  # noqa: OBJECTDB_PARAM - the acting character
    """A character's sheet by the name typed, through the GM-tool search (``grant_item``'s).

    A story owner may reach this too, but only GM trust finds a masked character by real name
    (staff always do).
    """
    from world.scenes.real_person import find_for_gm_tool  # noqa: PLC0415

    account = _account(actor)
    has_gm_trust = account is not None and account.gm_profile_or_none is not None
    matches = find_for_gm_tool(
        actor, name, gate_passed=has_gm_trust, global_search=True, quiet=True
    )
    if not matches:
        msg = f"No character found named '{name}'."
        raise CommandError(msg)
    if len(matches) > 1:
        msg = f"Multiple characters match '{name}'."
        raise CommandError(msg)
    sheet = matches[0].character_sheet
    if sheet is None:
        msg = f"'{name}' is not a character with a sheet."
        raise CommandError(msg)
    return sheet


def _resolve_faction(kind: SubjectKindWord, ref: str) -> tuple[str, dict[str, object]]:
    """A faction by name: an organization, a society, or, for ``faction``, whichever one it
    is (asking the caller to say which when a name is both)."""
    from world.societies.models import Organization, Society  # noqa: PLC0415
    from world.stories.constants import StakeSubjectKind  # noqa: PLC0415

    organization = (
        None
        if kind == SubjectKindWord.SOCIETY
        else Organization.objects.filter(name__iexact=ref).first()
    )
    society = (
        None if kind == SubjectKindWord.ORG else Society.objects.filter(name__iexact=ref).first()
    )
    if kind == SubjectKindWord.ORG:
        if organization is None:
            msg = f"No organization named '{ref}'."
            raise CommandError(msg)
        return StakeSubjectKind.FACTION, {"subject_organization": organization}
    if kind == SubjectKindWord.SOCIETY:
        if society is None:
            msg = f"No society named '{ref}'."
            raise CommandError(msg)
        return StakeSubjectKind.FACTION, {"subject_society": society}
    if organization is not None and society is not None:
        msg = (
            f"'{ref}' matches both an organization and a society — "
            "specify kind=org or kind=society."
        )
        raise CommandError(msg)
    if organization is not None:
        return StakeSubjectKind.FACTION, {"subject_organization": organization}
    if society is not None:
        return StakeSubjectKind.FACTION, {"subject_society": society}
    msg = f"No organization or society named '{ref}'."
    raise CommandError(msg)


def _resolve_subject(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    kind: SubjectKindWord,
    ref: str,
) -> tuple[str, dict[str, object]]:
    """The ``(subject_kind, typed fields)`` a subject reference names, for ``protect add`` and
    for a clearance request's identity path."""
    from world.items.models import ItemInstance  # noqa: PLC0415
    from world.stories.constants import StakeSubjectKind  # noqa: PLC0415

    ref = ref.strip()
    if not ref:
        msg = "The subject may not be blank."
        raise CommandError(msg)
    if kind in (SubjectKindWord.NPC_FATE, SubjectKindWord.PERSONAL_JEOPARDY):
        subject_kind = (
            StakeSubjectKind.NPC_FATE
            if kind == SubjectKindWord.NPC_FATE
            else StakeSubjectKind.PERSONAL_JEOPARDY
        )
        return subject_kind, {"subject_sheet": _resolve_character_sheet(actor, ref)}
    if kind == SubjectKindWord.ITEM:
        if not ref.isdigit():
            msg = "An item subject must be an item instance ID."
            raise CommandError(msg)
        item = ItemInstance.objects.filter(pk=ref).first()
        if item is None:
            msg = "No item instance with that ID exists."
            raise CommandError(msg)
        return StakeSubjectKind.ITEM, {"subject_item": item}
    if kind in (SubjectKindWord.ORG, SubjectKindWord.SOCIETY, SubjectKindWord.FACTION):
        return _resolve_faction(kind, ref)
    if kind == SubjectKindWord.LOCATION:
        return StakeSubjectKind.LOCATION, {"subject_label": ref}
    return StakeSubjectKind.CUSTOM, {"subject_label": ref}


def _protect_label(protected: StoryProtectedSubject) -> str:
    from world.stories.services.custody_clearance import subject_display_label  # noqa: PLC0415

    return subject_display_label(protected)


def _led_story(actor: ObjectDB, kwargs: dict[str, Any]) -> Story:  # noqa: OBJECTDB_PARAM - the acting character
    """The story the line names, once the caller is shown to own or lead it (or be staff)."""
    story = resolve_story_or_error(str(kwargs["story"]))
    _require_owner_or_lead(_account(actor), story)
    return story


@dataclass
class StoryProtectAddAction(StoryCommandAction):
    """Protect a subject for a story: custody a clearance request must get past."""

    key: str = "story_protect_add"
    name: str = "Protect A Story Subject"
    inputs: ClassVar[dict[str, InputKind]] = {
        "story": Number(minimum=1),
        "kind": Choice(SubjectKindWord),
        "subject": Text(),
        "beat": Number(minimum=1, optional=True),
        "notes": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.models import Beat, StoryProtectedSubject  # noqa: PLC0415
        from world.stories.permissions import beat_is_hidden_from  # noqa: PLC0415

        story = _led_story(actor, kwargs)
        subject_kind, typed_fields = _resolve_subject(
            actor, SubjectKindWord(_value(kwargs["kind"])), str(kwargs["subject"])
        )
        beat = None
        if kwargs.get("beat") is not None:
            beat = Beat.objects.filter(pk=kwargs["beat"]).select_related("episode__chapter").first()
            if beat is None or beat_is_hidden_from(_account(actor), beat):
                raise CommandError(NO_SUCH_BEAT)
            if beat.episode.chapter.story_id != story.pk:
                msg = "That beat does not belong to this story."
                raise CommandError(msg)
        protected = StoryProtectedSubject.objects.create(
            story=story,
            subject_kind=subject_kind,
            beat=beat,
            notes=str(kwargs.get("notes") or "").strip(),
            **typed_fields,
        )
        return [
            f"Protected #{protected.pk}: {_protect_label(protected)} "
            f"({protected.get_subject_kind_display()})."
        ]


@dataclass
class StoryProtectRemoveAction(StoryCommandAction):
    """Deactivate a protection. Soft, never a hard delete: its clearance trail hangs from it."""

    key: str = "story_protect_remove"
    name: str = "Remove A Story Protection"
    inputs: ClassVar[dict[str, InputKind]] = {
        "story": Number(minimum=1),
        "protected": Number(minimum=1),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.models import StoryProtectedSubject  # noqa: PLC0415

        story = _led_story(actor, kwargs)
        protected = StoryProtectedSubject.objects.filter(
            pk=kwargs["protected"], story=story
        ).first()
        if protected is None:
            msg = "No protected subject with that ID exists for this story."
            raise CommandError(msg)
        protected.is_active = False
        protected.save(update_fields=["is_active"])
        return [f"Deactivated protection #{protected.pk} ({_protect_label(protected)})."]


@dataclass
class StoryProtectListAction(StoryCommandAction):
    """List every protection, active or not, of a story."""

    key: str = "story_protect_list"
    name: str = "List Story Protections"
    inputs: ClassVar[dict[str, InputKind]] = {"story": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.models import StoryProtectedSubject  # noqa: PLC0415

        story = _led_story(actor, kwargs)
        protections = StoryProtectedSubject.objects.filter(story=story).order_by(
            "-created_at", "-pk"
        )
        if not protections:
            return [f"No protected subjects for story #{story.pk}."]
        lines = [f"Protected subjects for {story.title} (#{story.pk}):"]
        for protected in protections:
            active = "active" if protected.is_active else "inactive"
            beat_bit = f" beat=#{protected.beat_id}" if protected.beat_id else ""
            lines.append(
                f"  [{protected.pk}] {protected.get_subject_kind_display()}: "
                f"{_protect_label(protected)}{beat_bit} ({active})"
            )
        return lines


# ---------------------------------------------------------------------------
# Custody clearance (#2001)
# ---------------------------------------------------------------------------


def _clearance_or_error(clearance_id: int) -> CustodyClearance:
    from world.stories.models import CustodyClearance  # noqa: PLC0415

    clearance = (
        CustodyClearance.objects.select_related(
            "protected_subject__story__primary_table__gm", "requested_by__account"
        )
        .filter(pk=clearance_id)
        .first()
    )
    if clearance is None:
        msg = "No custody clearance with that ID exists."
        raise CommandError(msg)
    return clearance


def _requesting_story(story_id: int | None) -> Story | None:
    from world.stories.models import Story  # noqa: PLC0415

    if story_id is None:
        return None
    story = Story.objects.filter(pk=story_id).first()
    if story is None:
        msg = "No story with that ID exists."
        raise CommandError(msg)
    return story


def _create_missing_clearances(  # noqa: PLR0913 - one argument per request_clearance() field
    protections: list[StoryProtectedSubject],
    *,
    gm_profile: GMProfile,
    scope: str,
    requesting_story: Story | None,
    message: str,
    is_pk_path: bool,
) -> list[str]:
    """A pending clearance for each protection not already carrying a live request from the GM
    at that scope: skipped on the identity path, refused on the pk path. The lines told."""
    from world.stories.constants import CustodyClearanceStatus  # noqa: PLC0415
    from world.stories.models import CustodyClearance  # noqa: PLC0415
    from world.stories.services.custody_clearance import (  # noqa: PLC0415
        request_clearance,
        subject_display_label,
    )

    already_pending_ids = set(
        CustodyClearance.objects.filter(
            protected_subject_id__in=[protection.pk for protection in protections],
            requested_by=gm_profile,
            scope=scope,
            status__in=(CustodyClearanceStatus.PENDING, CustodyClearanceStatus.ESCALATED),
        ).values_list("protected_subject_id", flat=True)
    )
    if is_pk_path and protections[0].pk in already_pending_ids:
        msg = "You already have a live clearance request for this subject at this scope."
        raise CommandError(msg)
    created = [
        request_clearance(
            protected_subject=protection,
            requested_by=gm_profile,
            scope=scope,
            requesting_story=requesting_story,
            message=message,
        )
        for protection in protections
        if protection.pk not in already_pending_ids
    ]
    skipped = len(protections) - len(created)
    if not created:
        return [
            "You already have a live clearance request for every matching subject at this scope."
        ]
    lines = [f"Requested {scope} clearance ({len(created)} new):"]
    lines += [f"  [{c.pk}] {subject_display_label(c.protected_subject)}" for c in created]
    if skipped:
        lines.append(f"  ({skipped} already had a live request, skipped)")
    return lines


@dataclass
class ClearanceRequestAction(StoryCommandAction):
    """Request clearance for every active protection of one subject, named by what it is.

    Mirrors ``CustodyClearanceRequestSerializer``: any GM may request clearance for any active
    protected subject, across stories; a live duplicate at the same scope is skipped.
    """

    key: str = "clearance_request"
    name: str = "Request Custody Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {
        "kind": Choice(SubjectKindWord),
        "subject": Text(),
        "scope": Choice(CustodyScope),
        "story": Number(minimum=1, optional=True),
        "message": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.services.boundaries import _subject_identity  # noqa: PLC0415
        from world.stories.services.custody_clearance import (  # noqa: PLC0415
            matching_active_protected_subjects,
        )

        gm_profile = _require_gm_profile(_account(actor))
        requesting_story = _requesting_story(kwargs.get("story"))
        subject_kind, typed = _resolve_subject(
            actor, SubjectKindWord(_value(kwargs["kind"])), str(kwargs["subject"])
        )
        sheet = typed.get("subject_sheet")
        item = typed.get("subject_item")
        society = typed.get("subject_society")
        organization = typed.get("subject_organization")
        identity = _subject_identity(
            subject_kind,
            sheet.pk if sheet is not None else None,
            item.pk if item is not None else None,
            society.pk if society is not None else None,
            organization.pk if organization is not None else None,
            str(typed.get("subject_label", "")),
        )
        protections: list[StoryProtectedSubject] = matching_active_protected_subjects(identity)
        if not protections:
            msg = "No active protected subject matches that identity."
            raise CommandError(msg)
        return _create_missing_clearances(
            protections,
            gm_profile=gm_profile,
            scope=_value(kwargs["scope"]),
            requesting_story=requesting_story,
            message=str(kwargs.get("message") or "").strip(),
            is_pk_path=False,
        )


@dataclass
class ClearanceRequestProtectedAction(StoryCommandAction):
    """Request clearance for one protection by its number, as a custodian relays it."""

    key: str = "clearance_request_protected"
    name: str = "Request Custody Clearance By Number"
    inputs: ClassVar[dict[str, InputKind]] = {
        "protected": Number(minimum=1),
        "scope": Choice(CustodyScope),
        "story": Number(minimum=1, optional=True),
        "message": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.models import StoryProtectedSubject  # noqa: PLC0415

        gm_profile = _require_gm_profile(_account(actor))
        requesting_story = _requesting_story(kwargs.get("story"))
        protection = StoryProtectedSubject.objects.filter(
            pk=kwargs["protected"], is_active=True
        ).first()
        if protection is None:
            msg = "No active protected subject with that ID exists."
            raise CommandError(msg)
        return _create_missing_clearances(
            [protection],
            gm_profile=gm_profile,
            scope=_value(kwargs["scope"]),
            requesting_story=requesting_story,
            message=str(kwargs.get("message") or "").strip(),
            is_pk_path=True,
        )


def _decide(actor: ObjectDB | None, kwargs: dict[str, Any], *, grant: bool) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
    """Grant or deny a clearance. The protecting story's Lead GM only, with no staff bypass:
    staff act only through escalate and resolve. The exact ``IsClearanceCustodianGM`` wording is
    checked here, not left to the service's generic backstop."""
    from world.stories.exceptions import CustodyClearanceStateError  # noqa: PLC0415
    from world.stories.services.custody_clearance import (  # noqa: PLC0415
        deny_clearance,
        grant_clearance,
    )

    clearance = _clearance_or_error(kwargs["clearance"])
    gm_profile = _require_gm_profile(_account(actor))
    table = clearance.protected_subject.story.primary_table
    if table is None or table.gm_id != gm_profile.pk:
        msg = "Only the protecting story's Lead GM may decide this clearance."
        raise CommandError(msg)
    note = str(kwargs.get("note") or "").strip()
    try:
        if grant:
            updated = grant_clearance(clearance, granted_by=gm_profile, response_note=note)
        else:
            updated = deny_clearance(clearance, denied_by=gm_profile, response_note=note)
    except CustodyClearanceStateError as exc:
        raise CommandError(exc.user_message) from exc
    return [f"{'Granted' if grant else 'Denied'} clearance #{updated.pk} ({updated.scope})."]


@dataclass
class ClearanceGrantAction(StoryCommandAction):
    """Grant a clearance request: the protecting story's Lead GM."""

    key: str = "clearance_grant"
    name: str = "Grant Custody Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {
        "clearance": Number(minimum=1),
        "note": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _decide(actor, kwargs, grant=True)


@dataclass
class ClearanceDenyAction(StoryCommandAction):
    """Deny a clearance request: the protecting story's Lead GM."""

    key: str = "clearance_deny"
    name: str = "Deny Custody Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {
        "clearance": Number(minimum=1),
        "note": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _decide(actor, kwargs, grant=False)


@dataclass
class ClearanceEscalateAction(StoryCommandAction):
    """Escalate a clearance to staff review: the requesting GM only, as ``IsClearanceRequesterGM``.

    The service takes no actor, so this check is the whole authorization boundary. Eligibility
    (denied, or pending and stale) is the service's.
    """

    key: str = "clearance_escalate"
    name: str = "Escalate Custody Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {"clearance": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.exceptions import CustodyClearanceStateError  # noqa: PLC0415
        from world.stories.services.custody_clearance import escalate_clearance  # noqa: PLC0415

        clearance = _clearance_or_error(kwargs["clearance"])
        gm_profile = _require_gm_profile(_account(actor))
        if clearance.requested_by_id != gm_profile.pk:
            msg = "Only the requesting GM may escalate this clearance."
            raise CommandError(msg)
        try:
            updated = escalate_clearance(clearance)
        except CustodyClearanceStateError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"Escalated clearance #{updated.pk} to staff review."]


def _resolve_escalation(
    actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character
    kwargs: dict[str, Any],
    *,
    grant: bool,
) -> list[str]:
    """Staff decide an escalated clearance, as ``IsStaffForCustodyResolution``: no GM bypass."""
    from world.stories.exceptions import (  # noqa: PLC0415
        CustodyClearanceAuthorityError,
        CustodyClearanceStateError,
    )
    from world.stories.services.custody_clearance import resolve_escalation  # noqa: PLC0415

    account = _account(actor)
    if not (account and account.is_staff):
        msg = "Only staff may resolve an escalated custody clearance."
        raise CommandError(msg)
    clearance = _clearance_or_error(kwargs["clearance"])
    try:
        updated = resolve_escalation(
            clearance,
            staff_account=account,
            grant=grant,
            response_note=str(kwargs.get("note") or "").strip(),
        )
    except (CustodyClearanceStateError, CustodyClearanceAuthorityError) as exc:
        raise CommandError(exc.user_message) from exc
    return [
        f"{'Granted' if grant else 'Denied'} (staff) clearance #{updated.pk} ({updated.scope})."
    ]


@dataclass
class ClearanceResolveGrantAction(StoryCommandAction):
    """Staff grant an escalated clearance."""

    key: str = "clearance_resolve_grant"
    name: str = "Grant Escalated Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {
        "clearance": Number(minimum=1),
        "note": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _resolve_escalation(actor, kwargs, grant=True)


@dataclass
class ClearanceResolveDenyAction(StoryCommandAction):
    """Staff deny an escalated clearance."""

    key: str = "clearance_resolve_deny"
    name: str = "Deny Escalated Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {
        "clearance": Number(minimum=1),
        "note": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _resolve_escalation(actor, kwargs, grant=False)


@dataclass
class ClearanceRevokeAction(StoryCommandAction):
    """Revoke a clearance: the custodian GM's account, or staff standing in for them.

    Mirrors ``IsClearanceCustodianOrStaff``.
    """

    key: str = "clearance_revoke"
    name: str = "Revoke Custody Clearance"
    inputs: ClassVar[dict[str, InputKind]] = {"clearance": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.gm.models import GMProfile  # noqa: PLC0415
        from world.stories.exceptions import CustodyClearanceStateError  # noqa: PLC0415
        from world.stories.services.custody_clearance import revoke_clearance  # noqa: PLC0415

        clearance = _clearance_or_error(kwargs["clearance"])
        account = _account(actor)
        if not (account is not None and account.is_staff):
            try:
                gm_profile = account.gm_profile if account is not None else None
            except GMProfile.DoesNotExist:
                gm_profile = None
            table = clearance.protected_subject.story.primary_table
            if gm_profile is None or table is None or table.gm_id != gm_profile.pk:
                msg = "Only the protecting story's Lead GM or staff may revoke this clearance."
                raise CommandError(msg)
        try:
            revoke_clearance(clearance, revoked_by=account)
        except CustodyClearanceStateError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"Revoked clearance #{clearance.pk}."]


def _list_clearances(actor: ObjectDB | None, *, only_pending: bool) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
    """The caller's own requests and the requests aimed at stories they own or lead; staff see
    all. Mirrors ``CustodyClearanceViewSet.get_queryset``."""
    from django.db.models import Q  # noqa: PLC0415

    from world.stories.constants import CustodyClearanceStatus  # noqa: PLC0415
    from world.stories.models import CustodyClearance  # noqa: PLC0415
    from world.stories.permissions import stories_run_by  # noqa: PLC0415
    from world.stories.services.custody_clearance import subject_display_label  # noqa: PLC0415

    account = _account(actor)
    queryset = CustodyClearance.objects.select_related(
        "protected_subject__story__primary_table__gm__account", "requested_by__account"
    )
    if not (account and account.is_staff):
        run = stories_run_by(account or AnonymousUser())
        queryset = queryset.filter(
            Q(protected_subject__story__in=run.values("pk")) | Q(requested_by__account=account)
        )
    if only_pending:
        queryset = queryset.filter(status=CustodyClearanceStatus.PENDING)
    clearances = list(queryset.order_by("-created_at", "-pk"))
    if not clearances:
        return ["No custody clearances to show."]
    lines = ["Custody clearances:"]
    lines.extend(
        f"  [{c.pk}] {c.scope} — {subject_display_label(c.protected_subject)} — {c.status}"
        f" (requested by {c.requested_by.account.username})"
        for c in clearances
    )
    return lines


@dataclass
class ClearanceListAction(StoryCommandAction):
    """List the clearances the caller may see."""

    key: str = "clearance_list"
    name: str = "List Custody Clearances"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _list_clearances(actor, only_pending=False)


@dataclass
class ClearancePendingAction(StoryCommandAction):
    """List only the clearances still pending."""

    key: str = "clearance_pending"
    name: str = "List Pending Custody Clearances"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _list_clearances(actor, only_pending=True)


# ---------------------------------------------------------------------------
# Crossover invites (#2002)
# ---------------------------------------------------------------------------


def _episode_or_none(episode_id: int | None) -> Any:
    from world.stories.models import Episode  # noqa: PLC0415

    if episode_id is None:
        return None
    episode = Episode.objects.filter(pk=episode_id).first()
    if episode is None:
        msg = "No episode with that ID exists."
        raise CommandError(msg)
    return episode


def _invite_or_error(invite_id: int) -> CrossoverInvite:
    from world.stories.models import CrossoverInvite  # noqa: PLC0415

    invite = (
        CrossoverInvite.objects.select_related("event", "to_story", "from_gm__account")
        .filter(pk=invite_id)
        .first()
    )
    if invite is None:
        msg = "No crossover invite with that ID exists."
        raise CommandError(msg)
    return invite


@dataclass
class CrossoverInviteAction(StoryCommandAction):
    """Invite another GM's story into a shared event."""

    key: str = "crossover_invite"
    name: str = "Invite A Story To An Event"
    inputs: ClassVar[dict[str, InputKind]] = {
        "event": Number(minimum=1),
        "story": Number(minimum=1),
        "episode": Number(minimum=1, optional=True),
        "message": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.events.models import Event  # noqa: PLC0415
        from world.stories.exceptions import CrossoverError  # noqa: PLC0415
        from world.stories.models import Story  # noqa: PLC0415
        from world.stories.services.crossover import create_crossover_invite  # noqa: PLC0415

        gm_profile = _require_gm_profile(_account(actor))
        event = Event.objects.filter(pk=kwargs["event"]).first()
        if event is None:
            msg = "No event with that ID exists."
            raise CommandError(msg)
        story = Story.objects.filter(pk=kwargs["story"]).first()
        if story is None:
            msg = "No story with that ID exists."
            raise CommandError(msg)
        proposed_episode = _episode_or_none(kwargs.get("episode"))
        try:
            invite = create_crossover_invite(
                from_gm=gm_profile,
                event=event,
                to_story=story,
                proposed_episode=proposed_episode,
                message=str(kwargs.get("message") or "").strip(),
            )
        except CrossoverError as exc:
            raise CommandError(exc.user_message) from exc
        return [
            f"Crossover invite #{invite.pk} sent: {story.title} invited to event"
            f' "{event.name}" (status: pending).'
        ]


@dataclass
class CrossoverAcceptAction(StoryCommandAction):
    """Accept an invite: the invited story's Lead GM."""

    key: str = "crossover_accept"
    name: str = "Accept A Crossover Invite"
    inputs: ClassVar[dict[str, InputKind]] = {
        "invite": Number(minimum=1),
        "episode": Number(minimum=1, optional=True),
        "note": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.exceptions import CrossoverError  # noqa: PLC0415
        from world.stories.services.crossover import accept_crossover_invite  # noqa: PLC0415

        invite = _invite_or_error(kwargs["invite"])
        accepted_episode = _episode_or_none(kwargs.get("episode"))
        try:
            updated = accept_crossover_invite(
                invite=invite,
                accepting_account=_account(actor),
                accepted_episode=accepted_episode,
                response_note=str(kwargs.get("note") or "").strip(),
            )
        except CrossoverError as exc:
            raise CommandError(exc.user_message) from exc
        return [
            f"Crossover invite #{updated.pk} accepted: {updated.to_story.title}"
            " linked to the shared event."
        ]


@dataclass
class CrossoverDeclineAction(StoryCommandAction):
    """Decline an invite: the invited story's Lead GM."""

    key: str = "crossover_decline"
    name: str = "Decline A Crossover Invite"
    inputs: ClassVar[dict[str, InputKind]] = {
        "invite": Number(minimum=1),
        "note": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.exceptions import CrossoverError  # noqa: PLC0415
        from world.stories.services.crossover import decline_crossover_invite  # noqa: PLC0415

        invite = _invite_or_error(kwargs["invite"])
        try:
            updated = decline_crossover_invite(
                invite=invite,
                responding_account=_account(actor),
                response_note=str(kwargs.get("note") or "").strip(),
            )
        except CrossoverError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"Crossover invite #{updated.pk} declined."]


@dataclass
class CrossoverWithdrawAction(StoryCommandAction):
    """Withdraw an invite the caller sent."""

    key: str = "crossover_withdraw"
    name: str = "Withdraw A Crossover Invite"
    inputs: ClassVar[dict[str, InputKind]] = {"invite": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.exceptions import CrossoverError  # noqa: PLC0415
        from world.stories.services.crossover import withdraw_crossover_invite  # noqa: PLC0415

        invite = _invite_or_error(kwargs["invite"])
        try:
            updated = withdraw_crossover_invite(invite=invite, withdrawing_account=_account(actor))
        except CrossoverError as exc:
            raise CommandError(exc.user_message) from exc
        return [f"Crossover invite #{updated.pk} withdrawn."]


def _list_crossovers(actor: ObjectDB | None, *, only_pending: bool) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
    from django.db.models import Q  # noqa: PLC0415

    from world.stories.constants import CrossoverInviteStatus  # noqa: PLC0415
    from world.stories.models import CrossoverInvite  # noqa: PLC0415
    from world.stories.permissions import stories_run_by  # noqa: PLC0415

    account = _account(actor)
    if account is None:
        raise CommandError(_NEEDS_GM_PROFILE)
    queryset = CrossoverInvite.objects.filter(
        Q(from_gm__account=account) | Q(to_story__in=stories_run_by(account).values("pk"))
    )
    if only_pending:
        queryset = queryset.filter(status=CrossoverInviteStatus.PENDING)
    invites = list(
        queryset.order_by("-created_at").select_related("event", "to_story", "from_gm__account")
    )
    if not invites:
        return ["You have no crossover invites."]
    lines = ["Your crossover invites:"]
    for invite in invites:
        direction = "sent" if invite.from_gm.account_id == account.pk else "received"
        lines.append(
            f"  [{invite.pk}] {direction} — {invite.to_story.title}"
            f' / event "{invite.event.name}" ({invite.status})'
        )
    return lines


@dataclass
class CrossoverListAction(StoryCommandAction):
    """List the crossover invites the caller sent and received."""

    key: str = "crossover_list"
    name: str = "List Crossover Invites"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _list_crossovers(actor, only_pending=False)


@dataclass
class CrossoverPendingAction(StoryCommandAction):
    """List only the crossover invites still pending."""

    key: str = "crossover_pending"
    name: str = "List Pending Crossover Invites"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        return _list_crossovers(actor, only_pending=True)


# ---------------------------------------------------------------------------
# Scope, review and surrender (#2003, #2004)
# ---------------------------------------------------------------------------


@dataclass
class StoryScopeAction(StoryCommandAction):
    """Set a story's scope: the Lead GM, editable until a canon review clears it (#2003).

    Regional and world scopes ask for a canon review (#3304), cleared at once for a regional
    tier when the GM's level permits.
    """

    key: str = "story_scope"
    name: str = "Set Story Scope"
    inputs: ClassVar[dict[str, InputKind]] = {
        "story": Number(minimum=1),
        "scope": Choice(ImpactTier),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.gm.services import impact_tier_problem  # noqa: PLC0415
        from world.stories.constants import CanonReviewStatus  # noqa: PLC0415
        from world.stories.services.canon_review import (  # noqa: PLC0415
            ensure_canon_review_for_story,
            story_is_cleared,
        )

        story = _led_story(actor, kwargs)
        new_tier = ImpactTier(_value(kwargs["scope"]))
        account = _account(actor)
        if story_is_cleared(story):
            msg = "This story's scope cannot change, because a canon review has cleared it."
            raise CommandError(msg)
        problem = impact_tier_problem(account, new_tier)
        if problem:
            raise CommandError(problem)
        story.scope = new_tier
        story.save(update_fields=["scope"])
        lines = [f"Scope set to {new_tier} for {story.title}."]
        gm_profile = account.gm_profile_or_none if account else None
        review = ensure_canon_review_for_story(story, gm_profile)
        if review is not None:
            if review.status == CanonReviewStatus.CLEARED:
                lines.append("Canon review auto-cleared by your GM level.")
            elif review.status == CanonReviewStatus.PENDING:
                lines.append("Canon review requested; awaiting staff clearance.")
        return lines


@dataclass
class StoryReviewStatusAction(StoryCommandAction):
    """Show a story's scope and canon review state: the Lead GM's own readout (#2003)."""

    key: str = "story_review_status"
    name: str = "Story Review Status"
    inputs: ClassVar[dict[str, InputKind]] = {"story": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.stories.constants import CanonReviewStatus  # noqa: PLC0415
        from world.stories.services.canon_review import (  # noqa: PLC0415
            escalation_tier_for_story,
            latest_review_for_story,
            story_is_cleared,
        )

        story = _led_story(actor, kwargs)
        review = latest_review_for_story(story)
        lines = [f"Scope: {story.scope} (effective: {escalation_tier_for_story(story)})"]
        if story_is_cleared(story):
            lines.append("Canon review: CLEARED")
        elif review is not None:
            status_label = dict(CanonReviewStatus.choices).get(review.status, review.status)
            lines.append(f"Canon review: {status_label}")
            if review.notes:
                lines.append(f"  Notes: {review.notes}")
        else:
            lines.append("Canon review: none requested")
        return lines


@dataclass
class StorySurrenderAction(StoryCommandAction):
    """Surrender a story's oversight, as ``POST /api/stories/{id}/surrender/``.

    For the Lead GM and staff. Clears the primary table, so the story is seeking a GM (#2004).
    """

    key: str = "story_surrender"
    name: str = "Surrender A Story"
    inputs: ClassVar[dict[str, InputKind]] = {"story": Number(minimum=1)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.gm.services import surrender_character_story  # noqa: PLC0415
        from world.stories.permissions import user_leads_story  # noqa: PLC0415
        from world.stories.services.tables import detach_story_from_table  # noqa: PLC0415

        story = _led_story(actor, kwargs)
        account = _account(actor)
        if user_leads_story(account, story):
            surrender_character_story(story.primary_table.gm, story)
        elif account.is_staff:
            detach_story_from_table(story=story)
        else:
            msg = "You do not oversee this story."
            raise CommandError(msg)
        return [f"Surrendered oversight of {story.title}. It is now seeking a GM."]
