"""The ritual session verbs: list, draft, join, decline, fire and cancel (#5350).

The telnet face of ``world.magic.services.sessions``, the same services the web's
``RitualSessionViewSet`` calls. A ritual that carries setup words (the soul-tether's role and
resonance, a covenant's name, a durance's testament and path) hands them to its adapter in
``commands.ritual_adapters`` as typed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, ClassVar

from django.utils import timezone

from actions.base import Action
from actions.definitions.ritual_inputs import ANY_SESSION, LED_SESSION, SESSION_RITUAL
from actions.inputs.kinds import InputKind, Record, Target, Text
from actions.inputs.shapes import PersonSeen
from actions.types import ActionResult, TargetType
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.magic.models.sessions import RitualSession

_SETUP_WORDS = ("role", "resonance", "channel", "covenant", "organization")
_JOIN_WORDS = ("role", "resonance", "testament", "path")


def _advancement_error_message(exc: Exception) -> str:
    """A caller-safe error string from a ``ClassLevelAdvancementError``.

    Only ``AdvancementRequirementsNotMet`` carries the per-requirement ``failed`` list.
    """
    from world.progression.exceptions import AdvancementRequirementsNotMet  # noqa: PLC0415

    if isinstance(exc, AdvancementRequirementsNotMet) and exc.failed:
        return "; ".join(exc.failed)
    return exc.user_message


def _words(kwargs: dict[str, Any], names: tuple[str, ...]) -> dict[str, str]:
    """The setup words the line carried, as the adapters read them."""
    return {name: str(kwargs[name]) for name in names if kwargs.get(name)}


@dataclass
class _SessionAction(Action):
    """What every session verb shares."""

    category: str = "magic"
    target_type: TargetType = TargetType.SELF


@dataclass
class ListRitualSessionsAction(_SessionAction):
    """The sessions you lead or are invited to. A listing."""

    key: str = "list_ritual_sessions"
    name: str = "Ritual sessions"
    icon: str = "list"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from django.db.models import Q  # noqa: PLC0415

        from world.magic.models.sessions import RitualSession  # noqa: PLC0415
        from world.magic.services.sessions import sessions_closed_to  # noqa: PLC0415

        sheet = actor.sheet_data
        sessions = list(
            RitualSession.objects.filter(
                Q(initiator=sheet) | Q(participants__character_sheet=sheet),
                expires_at__gt=timezone.now(),
            )
            .exclude(pk__in=sessions_closed_to({sheet.pk}))
            .distinct()
            .select_related("ritual", "initiator__character")
            .prefetch_related("participants__persona")  # noqa: PREFETCH_STRING
        )
        if not sessions:
            return ActionResult(success=True, message="You have no pending ritual sessions.")
        lines = ["|wPending ritual sessions:|n"]
        for session in sessions:
            # Each is named by the face on the row, whatever is worn since (#5403).
            names = {p.character_sheet_id: p.name_shown() for p in session.participants.all()}
            summary = ", ".join(f"{p.name_shown()}:{p.state}" for p in session.participants.all())
            leader = names.get(
                session.initiator_id
            ) or session.initiator.character.get_display_name(actor)
            lines.append(f"  [#{session.pk}] {session.ritual.player_name} (by {leader}): {summary}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class DraftRitualSessionAction(_SessionAction):
    """Draft a session of a ritual that takes several people, and invite them."""

    key: str = "draft_ritual_session"
    name: str = "Draft a ritual session"
    icon: str = "scroll"

    inputs: ClassVar[dict[str, InputKind]] = {
        "ritual": Record(SESSION_RITUAL),
        "invite": Target(PersonSeen(), many=True),
        **{name: Text(optional=True) for name in _SETUP_WORDS},
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from commands.ritual_adapters import get_adapter  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            SESSION_REFUSALS,
            draft_session,
        )
        from world.scenes.name_search import worn_persona  # noqa: PLC0415

        ritual = kwargs["ritual"]
        # The invitation is for the face the name typed names (#5403).
        invited = kwargs["invite"]
        try:
            parse = get_adapter(ritual).parse_draft(
                kwargs=_words(kwargs, _SETUP_WORDS), caller=actor
            )
            session = draft_session(
                ritual=ritual,
                initiator=actor.sheet_data,
                proposed_terms="",
                session_kwargs=parse.session_kwargs,
                invitee_sheets=[],
                invitee_faces=[each.persona for each in invited],
                session_references=parse.session_references,
                initiator_participant_kwargs=parse.initiator_participant_kwargs,
                initiator_references=parse.initiator_references,
                expires_at=timezone.now() + timedelta(hours=24),
            )
        except CommandError as err:
            return ActionResult(success=False, message=str(err))
        except SESSION_REFUSALS as exc:
            return ActionResult(success=False, message=exc.user_message)
        invite_list = ", ".join(
            each.character.get_display_name(actor)
            if each.persona == worn_persona(each.character)
            else each.persona.name
            for each in invited
        )
        return ActionResult(
            success=True,
            message=(
                f"Ritual session #{session.pk} drafted: {ritual.player_name}. "
                f"Invited: {invite_list}. "
                f"Use 'ritual fire {session.pk}' once all have joined."
            ),
        )


@dataclass
class JoinRitualSessionAction(_SessionAction):
    """Accept your invitation to a session."""

    key: str = "join_ritual_session"
    name: str = "Join a ritual session"
    icon: str = "user-plus"

    inputs: ClassVar[dict[str, InputKind]] = {
        "session": Record(ANY_SESSION),
        **{name: Text(optional=True) for name in _JOIN_WORDS},
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from commands.ritual_adapters import get_adapter  # noqa: PLC0415
        from world.magic.exceptions import SessionNotInPendingError  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            SESSION_REFUSALS,
            accept_session,
            invitation_to_answer,
        )

        session_id = kwargs["session"].pk
        participant = invitation_to_answer(session_id, [actor.sheet_data.pk])
        if participant is None:
            return ActionResult(
                success=False,
                message=f"You are not an invited participant of session #{session_id}.",
            )
        try:
            parse = get_adapter(participant.session.ritual).parse_join(
                kwargs=_words(kwargs, _JOIN_WORDS), caller=actor
            )
            accept_session(
                participant=participant,
                participant_kwargs=parse.participant_kwargs,
                references=parse.references,
            )
        except CommandError as err:
            return ActionResult(success=False, message=str(err))
        except SessionNotInPendingError:
            return ActionResult(
                success=False, message=f"You have already responded to session #{session_id}."
            )
        except SESSION_REFUSALS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return self._auto_fire_or_joined(participant, session_id)

    @staticmethod
    def _auto_fire_or_joined(participant: Any, session_id: int) -> ActionResult:
        """Fire the session when the adapter says to, else say you have joined."""
        from commands.ritual_adapters import get_adapter  # noqa: PLC0415
        from world.magic.exceptions import ThresholdNotMetError  # noqa: PLC0415
        from world.magic.services.sessions import SESSION_REFUSALS, fire_session  # noqa: PLC0415
        from world.progression.exceptions import ClassLevelAdvancementError  # noqa: PLC0415

        adapter = get_adapter(participant.session.ritual)
        if not adapter.should_auto_fire(session=participant.session):
            return ActionResult(
                success=True, message=f"You have joined ritual session #{session_id}."
            )
        try:
            fire_session(session=participant.session)
        except ThresholdNotMetError:
            return ActionResult(
                success=True,
                message=(
                    "You have joined. The rite cannot start until others join "
                    f"(session #{session_id})."
                ),
            )
        except ClassLevelAdvancementError as exc:
            return ActionResult(success=False, message=_advancement_error_message(exc))
        except SESSION_REFUSALS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"The rite is complete: session #{session_id}.")


@dataclass
class DeclineRitualSessionAction(_SessionAction):
    """Decline your invitation to a session."""

    key: str = "decline_ritual_session"
    name: str = "Decline a ritual session"
    icon: str = "x"

    inputs: ClassVar[dict[str, InputKind]] = {"session": Record(ANY_SESSION)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.exceptions import SessionNotInPendingError  # noqa: PLC0415
        from world.magic.models.sessions import RitualSession  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            decline_session,
            invitation_to_answer,
        )

        session_id = kwargs["session"].pk
        participant = invitation_to_answer(session_id, [actor.sheet_data.pk])
        if participant is None:
            return ActionResult(
                success=False,
                message=f"You are not an invited participant of session #{session_id}.",
            )
        try:
            decline_session(participant=participant)
        except SessionNotInPendingError:
            return ActionResult(
                success=False, message=f"You have already responded to session #{session_id}."
            )
        if not RitualSession.objects.filter(pk=session_id).exists():
            return ActionResult(
                success=True,
                message=(
                    f"You declined session #{session_id}. The session is dissolved because "
                    "too few people are left to hold it."
                ),
            )
        return ActionResult(success=True, message=f"You declined ritual session #{session_id}.")


@dataclass
class FireRitualSessionAction(_SessionAction):
    """Fire a session you lead, once the others have joined."""

    key: str = "fire_ritual_session"
    name: str = "Fire a ritual session"
    icon: str = "flame"

    inputs: ClassVar[dict[str, InputKind]] = {"session": Record(LED_SESSION)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.exceptions import ThresholdNotMetError  # noqa: PLC0415
        from world.magic.services.sessions import (  # noqa: PLC0415
            SESSION_REFUSALS,
            fire_session,
        )
        from world.progression.exceptions import ClassLevelAdvancementError  # noqa: PLC0415

        session: RitualSession = kwargs["session"]
        # Read now: firing deletes the session.
        ritual_name = session.ritual.player_name
        try:
            fire_session(session=session)
        except ThresholdNotMetError:
            return ActionResult(
                success=False,
                message=(
                    f"Session #{session.pk} cannot fire yet. Not all participants have responded."
                ),
            )
        except ClassLevelAdvancementError as exc:
            return ActionResult(success=False, message=_advancement_error_message(exc))
        except SESSION_REFUSALS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"{ritual_name} is complete.")


@dataclass
class CancelRitualSessionAction(_SessionAction):
    """Cancel a pending session you lead."""

    key: str = "cancel_ritual_session"
    name: str = "Cancel a ritual session"
    icon: str = "ban"

    inputs: ClassVar[dict[str, InputKind]] = {"session": Record(LED_SESSION)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.services.sessions import cancel_session  # noqa: PLC0415

        session: RitualSession = kwargs["session"]
        session_id = session.pk
        cancel_session(session=session)
        return ActionResult(
            success=True, message=f"Ritual session #{session_id} has been cancelled."
        )
